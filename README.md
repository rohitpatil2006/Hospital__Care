# MediTrack — Hospital Management System

A Flask + SQLite hospital management system with three login roles: **Admin**, **Doctor**, and **Patient**.

## Features
- **Login system** with role-based access (admin / doctor / patient), passwords hashed with Werkzeug
- **Patient registration & records** — self-registration, admin-managed records, ward/bed assignment
- **Doctor & appointment scheduling** — patients request appointments, doctors approve/complete/cancel
- **Admin dashboard** — live stats (patients, doctors, staff, bed occupancy, revenue), billing, staff management, bed management

## Local setup
```bash
pip install -r requirements.txt
python app.py
```
Visit `http://localhost:5000`. A SQLite file `hospital.db` is created automatically on first run.

**Demo admin login:** `admin` / `admin123`

## Project structure
```
hms/
├── app.py              # all routes + DB logic
├── requirements.txt
├── templates/           # Jinja2 templates
└── static/style.css     # design system
```

## Deploying to Render.com
1. Push this folder to a new GitHub repo (drag-and-drop upload works fine on GitHub's web UI — just drag the whole `hms` folder contents in, keeping `templates/` and `static/` as subfolders).
2. On Render: **New → Web Service** → connect the repo.
3. Settings:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app`
4. Add an environment variable `SECRET_KEY` with any random string (optional but recommended).
5. Deploy. Render assigns the `PORT` env var automatically; `app.py` already reads it.

**Note on the database:** Render's free tier uses an ephemeral filesystem, so `hospital.db` resets on every redeploy/restart. That's fine for a college demo. For anything persistent, add a Render PostgreSQL instance later and swap the `sqlite3` calls for `psycopg2`/SQLAlchemy.

## Default accounts
- Admin is seeded automatically (`admin` / `admin123`).
- Doctor accounts are created by the admin from **Doctors → Add doctor**.
- Patients can self-register from the login page, or be added by the admin.
