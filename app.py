import sqlite3
import os
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "hms-dev-secret-key-change-in-prod")

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hospital.db")


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    fresh = not os.path.exists(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    c = conn.cursor()

    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin','doctor','patient')),
            name TEXT NOT NULL,
            email TEXT,
            phone TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE REFERENCES users(id),
            specialization TEXT,
            available_days TEXT,
            consult_fee REAL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE REFERENCES users(id),
            age INTEGER,
            gender TEXT,
            blood_group TEXT,
            address TEXT,
            disease TEXT,
            admission_date TEXT,
            bed_id INTEGER REFERENCES beds(id)
        );

        CREATE TABLE IF NOT EXISTS staff (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            role TEXT,
            phone TEXT,
            shift TEXT,
            salary REAL
        );

        CREATE TABLE IF NOT EXISTS beds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ward TEXT NOT NULL,
            bed_number TEXT NOT NULL,
            status TEXT DEFAULT 'available' CHECK(status IN ('available','occupied'))
        );

        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER REFERENCES patients(id),
            doctor_id INTEGER REFERENCES doctors(id),
            appt_date TEXT NOT NULL,
            appt_time TEXT NOT NULL,
            reason TEXT,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending','approved','completed','cancelled'))
        );

        CREATE TABLE IF NOT EXISTS billing (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER REFERENCES patients(id),
            description TEXT,
            amount REAL NOT NULL,
            status TEXT DEFAULT 'unpaid' CHECK(status IN ('unpaid','paid')),
            bill_date TEXT DEFAULT (datetime('now'))
        );
        """
    )

    if fresh:
        # seed a default admin account
        c.execute(
            "INSERT INTO users (username, password_hash, role, name, email) VALUES (?,?,?,?,?)",
            ("admin", generate_password_hash("admin123"), "admin", "System Administrator", "admin@hms.local"),
        )
        # seed a few beds
        for ward, count in [("General Ward", 10), ("ICU", 4), ("Maternity", 4)]:
            for i in range(1, count + 1):
                c.execute("INSERT INTO beds (ward, bed_number, status) VALUES (?,?,'available')",
                          (ward, f"{ward[:1]}{i:02d}"))
        conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to continue.", "error")
                return redirect(url_for("login"))
            if session.get("role") not in roles:
                flash("You don't have access to that page.", "error")
                return redirect(url_for(f"{session.get('role')}_dashboard"))
            return f(*args, **kwargs)
        return wrapper
    return decorator


@app.context_processor
def inject_user():
    return dict(current_user_name=session.get("name"), current_role=session.get("role"))


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for(f"{session['role']}_dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["role"] = user["role"]
            session["name"] = user["name"]
            flash(f"Welcome back, {user['name']}.", "success")
            return redirect(url_for(f"{user['role']}_dashboard"))
        flash("Incorrect username or password.", "error")
    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        db = get_db()
        username = request.form["username"].strip()
        existing = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if existing:
            flash("That username is already taken.", "error")
            return render_template("register.html")

        pw_hash = generate_password_hash(request.form["password"])
        cur = db.execute(
            "INSERT INTO users (username, password_hash, role, name, email, phone) VALUES (?,?,?,?,?,?)",
            (username, pw_hash, "patient", request.form["name"], request.form.get("email"), request.form.get("phone")),
        )
        user_id = cur.lastrowid
        db.execute(
            "INSERT INTO patients (user_id, age, gender, blood_group, address) VALUES (?,?,?,?,?)",
            (user_id, request.form.get("age") or None, request.form.get("gender"),
             request.form.get("blood_group"), request.form.get("address")),
        )
        db.commit()
        flash("Account created. You can log in now.", "success")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You've been logged out.", "success")
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# ADMIN routes
# ---------------------------------------------------------------------------
@app.route("/admin/dashboard")
@role_required("admin")
def admin_dashboard():
    db = get_db()
    stats = {
        "patients": db.execute("SELECT COUNT(*) c FROM patients").fetchone()["c"],
        "doctors": db.execute("SELECT COUNT(*) c FROM doctors").fetchone()["c"],
        "staff": db.execute("SELECT COUNT(*) c FROM staff").fetchone()["c"],
        "beds_available": db.execute("SELECT COUNT(*) c FROM beds WHERE status='available'").fetchone()["c"],
        "beds_occupied": db.execute("SELECT COUNT(*) c FROM beds WHERE status='occupied'").fetchone()["c"],
        "pending_appts": db.execute("SELECT COUNT(*) c FROM appointments WHERE status='pending'").fetchone()["c"],
        "unpaid_bills": db.execute("SELECT COUNT(*) c FROM billing WHERE status='unpaid'").fetchone()["c"],
        "revenue": db.execute("SELECT COALESCE(SUM(amount),0) s FROM billing WHERE status='paid'").fetchone()["s"],
    }
    recent_appts = db.execute(
        """SELECT a.*, pu.name as patient_name, du.name as doctor_name
           FROM appointments a
           JOIN patients p ON a.patient_id = p.id JOIN users pu ON p.user_id = pu.id
           JOIN doctors d ON a.doctor_id = d.id JOIN users du ON d.user_id = du.id
           ORDER BY a.id DESC LIMIT 6"""
    ).fetchall()
    return render_template("admin_dashboard.html", stats=stats, recent_appts=recent_appts)


@app.route("/admin/patients", methods=["GET", "POST"])
@role_required("admin")
def admin_patients():
    db = get_db()
    if request.method == "POST":
        pw_hash = generate_password_hash(request.form["password"])
        try:
            cur = db.execute(
                "INSERT INTO users (username, password_hash, role, name, email, phone) VALUES (?,?,?,?,?,?)",
                (request.form["username"], pw_hash, "patient", request.form["name"],
                 request.form.get("email"), request.form.get("phone")),
            )
            user_id = cur.lastrowid
            db.execute(
                "INSERT INTO patients (user_id, age, gender, blood_group, address, disease, admission_date) "
                "VALUES (?,?,?,?,?,?,?)",
                (user_id, request.form.get("age") or None, request.form.get("gender"),
                 request.form.get("blood_group"), request.form.get("address"),
                 request.form.get("disease"), request.form.get("admission_date") or None),
            )
            db.commit()
            flash("Patient added.", "success")
        except sqlite3.IntegrityError:
            flash("Username already exists.", "error")
        return redirect(url_for("admin_patients"))

    patients = db.execute(
        """SELECT p.*, u.name, u.username, u.email, u.phone, b.bed_number, b.ward
           FROM patients p JOIN users u ON p.user_id = u.id
           LEFT JOIN beds b ON p.bed_id = b.id ORDER BY p.id DESC"""
    ).fetchall()
    beds = db.execute("SELECT * FROM beds WHERE status='available' ORDER BY ward, bed_number").fetchall()
    return render_template("admin_patients.html", patients=patients, beds=beds)


@app.route("/admin/patients/<int:patient_id>/delete", methods=["POST"])
@role_required("admin")
def admin_delete_patient(patient_id):
    db = get_db()
    row = db.execute("SELECT user_id, bed_id FROM patients WHERE id=?", (patient_id,)).fetchone()
    if row:
        if row["bed_id"]:
            db.execute("UPDATE beds SET status='available' WHERE id=?", (row["bed_id"],))
        db.execute("DELETE FROM appointments WHERE patient_id=?", (patient_id,))
        db.execute("DELETE FROM billing WHERE patient_id=?", (patient_id,))
        db.execute("DELETE FROM patients WHERE id=?", (patient_id,))
        db.execute("DELETE FROM users WHERE id=?", (row["user_id"],))
        db.commit()
        flash("Patient record removed.", "success")
    return redirect(url_for("admin_patients"))


@app.route("/admin/patients/<int:patient_id>/assign-bed", methods=["POST"])
@role_required("admin")
def admin_assign_bed(patient_id):
    db = get_db()
    bed_id = request.form.get("bed_id")
    prev = db.execute("SELECT bed_id FROM patients WHERE id=?", (patient_id,)).fetchone()
    if prev and prev["bed_id"]:
        db.execute("UPDATE beds SET status='available' WHERE id=?", (prev["bed_id"],))
    if bed_id:
        db.execute("UPDATE beds SET status='occupied' WHERE id=?", (bed_id,))
        db.execute("UPDATE patients SET bed_id=? WHERE id=?", (bed_id, patient_id))
    else:
        db.execute("UPDATE patients SET bed_id=NULL WHERE id=?", (patient_id,))
    db.commit()
    flash("Bed assignment updated.", "success")
    return redirect(url_for("admin_patients"))


@app.route("/admin/doctors", methods=["GET", "POST"])
@role_required("admin")
def admin_doctors():
    db = get_db()
    if request.method == "POST":
        pw_hash = generate_password_hash(request.form["password"])
        try:
            cur = db.execute(
                "INSERT INTO users (username, password_hash, role, name, email, phone) VALUES (?,?,?,?,?,?)",
                (request.form["username"], pw_hash, "doctor", request.form["name"],
                 request.form.get("email"), request.form.get("phone")),
            )
            user_id = cur.lastrowid
            db.execute(
                "INSERT INTO doctors (user_id, specialization, available_days, consult_fee) VALUES (?,?,?,?)",
                (user_id, request.form.get("specialization"), request.form.get("available_days"),
                 request.form.get("consult_fee") or 0),
            )
            db.commit()
            flash("Doctor added.", "success")
        except sqlite3.IntegrityError:
            flash("Username already exists.", "error")
        return redirect(url_for("admin_doctors"))

    doctors = db.execute(
        """SELECT d.*, u.name, u.username, u.email, u.phone
           FROM doctors d JOIN users u ON d.user_id = u.id ORDER BY d.id DESC"""
    ).fetchall()
    return render_template("admin_doctors.html", doctors=doctors)


@app.route("/admin/doctors/<int:doctor_id>/delete", methods=["POST"])
@role_required("admin")
def admin_delete_doctor(doctor_id):
    db = get_db()
    row = db.execute("SELECT user_id FROM doctors WHERE id=?", (doctor_id,)).fetchone()
    if row:
        db.execute("DELETE FROM appointments WHERE doctor_id=?", (doctor_id,))
        db.execute("DELETE FROM doctors WHERE id=?", (doctor_id,))
        db.execute("DELETE FROM users WHERE id=?", (row["user_id"],))
        db.commit()
        flash("Doctor removed.", "success")
    return redirect(url_for("admin_doctors"))


@app.route("/admin/staff", methods=["GET", "POST"])
@role_required("admin")
def admin_staff():
    db = get_db()
    if request.method == "POST":
        db.execute(
            "INSERT INTO staff (name, role, phone, shift, salary) VALUES (?,?,?,?,?)",
            (request.form["name"], request.form["role"], request.form.get("phone"),
             request.form.get("shift"), request.form.get("salary") or 0),
        )
        db.commit()
        flash("Staff member added.", "success")
        return redirect(url_for("admin_staff"))
    staff = db.execute("SELECT * FROM staff ORDER BY id DESC").fetchall()
    return render_template("admin_staff.html", staff=staff)


@app.route("/admin/staff/<int:staff_id>/delete", methods=["POST"])
@role_required("admin")
def admin_delete_staff(staff_id):
    db = get_db()
    db.execute("DELETE FROM staff WHERE id=?", (staff_id,))
    db.commit()
    flash("Staff record removed.", "success")
    return redirect(url_for("admin_staff"))


@app.route("/admin/beds", methods=["GET", "POST"])
@role_required("admin")
def admin_beds():
    db = get_db()
    if request.method == "POST":
        db.execute("INSERT INTO beds (ward, bed_number, status) VALUES (?,?,'available')",
                   (request.form["ward"], request.form["bed_number"]))
        db.commit()
        flash("Bed added.", "success")
        return redirect(url_for("admin_beds"))
    beds = db.execute(
        """SELECT b.*, u.name as patient_name FROM beds b
           LEFT JOIN patients p ON p.bed_id = b.id LEFT JOIN users u ON p.user_id = u.id
           ORDER BY b.ward, b.bed_number"""
    ).fetchall()
    return render_template("admin_beds.html", beds=beds)


@app.route("/admin/beds/<int:bed_id>/delete", methods=["POST"])
@role_required("admin")
def admin_delete_bed(bed_id):
    db = get_db()
    db.execute("UPDATE patients SET bed_id=NULL WHERE bed_id=?", (bed_id,))
    db.execute("DELETE FROM beds WHERE id=?", (bed_id,))
    db.commit()
    flash("Bed removed.", "success")
    return redirect(url_for("admin_beds"))


@app.route("/admin/billing", methods=["GET", "POST"])
@role_required("admin")
def admin_billing():
    db = get_db()
    if request.method == "POST":
        db.execute(
            "INSERT INTO billing (patient_id, description, amount, status) VALUES (?,?,?, 'unpaid')",
            (request.form["patient_id"], request.form["description"], request.form["amount"]),
        )
        db.commit()
        flash("Bill created.", "success")
        return redirect(url_for("admin_billing"))
    bills = db.execute(
        """SELECT bl.*, u.name as patient_name FROM billing bl
           JOIN patients p ON bl.patient_id = p.id JOIN users u ON p.user_id = u.id
           ORDER BY bl.id DESC"""
    ).fetchall()
    patients = db.execute(
        "SELECT p.id, u.name FROM patients p JOIN users u ON p.user_id = u.id ORDER BY u.name"
    ).fetchall()
    return render_template("admin_billing.html", bills=bills, patients=patients)


@app.route("/admin/billing/<int:bill_id>/mark-paid", methods=["POST"])
@role_required("admin")
def admin_mark_paid(bill_id):
    db = get_db()
    db.execute("UPDATE billing SET status='paid' WHERE id=?", (bill_id,))
    db.commit()
    flash("Bill marked as paid.", "success")
    return redirect(url_for("admin_billing"))


# ---------------------------------------------------------------------------
# DOCTOR routes
# ---------------------------------------------------------------------------
def get_doctor_id():
    db = get_db()
    row = db.execute("SELECT id FROM doctors WHERE user_id=?", (session["user_id"],)).fetchone()
    return row["id"] if row else None


@app.route("/doctor/dashboard")
@role_required("doctor")
def doctor_dashboard():
    db = get_db()
    doctor_id = get_doctor_id()
    appts = db.execute(
        """SELECT a.*, u.name as patient_name, u.phone as patient_phone
           FROM appointments a JOIN patients p ON a.patient_id = p.id JOIN users u ON p.user_id = u.id
           WHERE a.doctor_id=? ORDER BY a.appt_date, a.appt_time""",
        (doctor_id,),
    ).fetchall()
    stats = {
        "pending": sum(1 for a in appts if a["status"] == "pending"),
        "approved": sum(1 for a in appts if a["status"] == "approved"),
        "completed": sum(1 for a in appts if a["status"] == "completed"),
    }
    return render_template("doctor_dashboard.html", appts=appts, stats=stats)


@app.route("/doctor/appointments/<int:appt_id>/status", methods=["POST"])
@role_required("doctor")
def doctor_update_appt(appt_id):
    db = get_db()
    new_status = request.form["status"]
    db.execute(
        "UPDATE appointments SET status=? WHERE id=? AND doctor_id=?",
        (new_status, appt_id, get_doctor_id()),
    )
    db.commit()
    flash("Appointment updated.", "success")
    return redirect(url_for("doctor_dashboard"))


# ---------------------------------------------------------------------------
# PATIENT routes
# ---------------------------------------------------------------------------
def get_patient_id():
    db = get_db()
    row = db.execute("SELECT id FROM patients WHERE user_id=?", (session["user_id"],)).fetchone()
    return row["id"] if row else None


@app.route("/patient/dashboard")
@role_required("patient")
def patient_dashboard():
    db = get_db()
    patient_id = get_patient_id()
    profile = db.execute(
        """SELECT p.*, u.name, u.email, u.phone, b.bed_number, b.ward
           FROM patients p JOIN users u ON p.user_id=u.id
           LEFT JOIN beds b ON p.bed_id=b.id WHERE p.id=?""",
        (patient_id,),
    ).fetchone()
    appts = db.execute(
        """SELECT a.*, u.name as doctor_name, d.specialization
           FROM appointments a JOIN doctors d ON a.doctor_id=d.id JOIN users u ON d.user_id=u.id
           WHERE a.patient_id=? ORDER BY a.appt_date DESC""",
        (patient_id,),
    ).fetchall()
    bills = db.execute("SELECT * FROM billing WHERE patient_id=? ORDER BY id DESC", (patient_id,)).fetchall()
    return render_template("patient_dashboard.html", profile=profile, appts=appts, bills=bills)


@app.route("/patient/book-appointment", methods=["GET", "POST"])
@role_required("patient")
def book_appointment():
    db = get_db()
    if request.method == "POST":
        db.execute(
            "INSERT INTO appointments (patient_id, doctor_id, appt_date, appt_time, reason, status) "
            "VALUES (?,?,?,?,?, 'pending')",
            (get_patient_id(), request.form["doctor_id"], request.form["appt_date"],
             request.form["appt_time"], request.form.get("reason")),
        )
        db.commit()
        flash("Appointment requested. The doctor will confirm shortly.", "success")
        return redirect(url_for("patient_dashboard"))
    doctors = db.execute(
        "SELECT d.id, u.name, d.specialization FROM doctors d JOIN users u ON d.user_id=u.id ORDER BY u.name"
    ).fetchall()
    return render_template("book_appointment.html", doctors=doctors, today=datetime.now().strftime("%Y-%m-%d"))


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
else:
    init_db()
