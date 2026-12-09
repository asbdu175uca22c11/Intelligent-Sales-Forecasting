"""Main Flask application: routes, authentication, database access and report download."""
import csv
import io
import json
import os
import sqlite3
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from functools import wraps

import pandas as pd
from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from secrets import token_hex

from config import Config
from models.forecasting import ForecastError, run_forecast, segment_customers
from models.preprocessing import (DataValidationError, build_analytics,
                                  load_and_clean, to_daily_series)


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    print("DATABASE IN USE:", app.config["DATABASE"])
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)

    # ---------------- database helpers ----------------
    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    # ---------------- security helpers ----------------

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = token_hex(16)
        return session["csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.context_processor
    def inject_membership():
        if "user_id" in session:
            return {"membership": membership_status(session["user_id"])}
        return {"membership": None}

    @app.before_request
    def check_csrf():
        if request.method == "POST" and not app.config.get("TESTING_DISABLE_CSRF"):
            sent = request.form.get("csrf_token")
            if not sent or sent != session.get("csrf"):
                abort(400, "Invalid form token. Please reload the page and try again.")

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):

            if "user_id" not in session:
                flash("Please log in first.", "warning")
                return redirect(url_for("login"))

            user = get_db().execute(
                "SELECT is_active, session_version FROM users WHERE user_id = ?",
                (session["user_id"],)
            ).fetchone()

            if not user or user["is_active"] == 0:
                session.clear()
                flash(
                    "Your account is blocked or unavailable. Please contact the administrator.",
                    "danger"
                )
                return redirect(url_for("login"))

            if session.get("session_version") != user["session_version"]:
                session.clear()
                flash(
                    "Your session has expired. Please log in again.",
                    "warning"
                )
                return redirect(url_for("login"))

            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in first.", "warning")
                return redirect(url_for("login"))

            user = get_db().execute(
                "SELECT plan FROM users WHERE user_id = ?",
                (session["user_id"],)
            ).fetchone()

            if not user or user["plan"] != "admin":
                abort(403)

            return view(*args, **kwargs)
        return wrapped

    def allowed_file(name):
        return "." in name and name.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]

    def get_own_dataset(dataset_id):
        row = get_db().execute(
            "SELECT * FROM datasets WHERE dataset_id = ? AND user_id = ?",
            (dataset_id, session["user_id"])
        ).fetchone()

        if row is None:
            abort(404)

        return row

    def dataset_path(row):
        return os.path.join(app.config["UPLOAD_FOLDER"], row["stored_filename"])

    # ---------------- membership and usage helpers ----------------

    FREE_DAILY_LIMIT = 5

    def usage_date():
        return datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()

    def membership_status(user_id):
        db = get_db()

        user = db.execute(
            "SELECT plan FROM users WHERE user_id = ?",
            (user_id,)
        ).fetchone()

        plan = user["plan"] if user else "free"
        today = usage_date()
        counts = {}

        for kind in ("upload", "forecast"):
            row = db.execute(
                "SELECT usage_count FROM daily_usage "
                "WHERE user_id = ? AND usage_date = ? AND usage_type = ?",
                (user_id, today, kind)
            ).fetchone()

            counts[kind] = row["usage_count"] if row else 0

        return {
            "plan": plan,
            "usage": counts,
            "limit": FREE_DAILY_LIMIT,
            "date": today
        }

    def quota_available(user_id, kind):
        status = membership_status(user_id)

        return (
            status["plan"] in ("premium", "admin")
            or status["usage"][kind] < FREE_DAILY_LIMIT
        )

    def record_usage(user_id, kind):
        db = get_db()

        db.execute("""
            INSERT INTO daily_usage
            (user_id, usage_date, usage_type, usage_count)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(user_id, usage_date, usage_type)
            DO UPDATE SET usage_count = usage_count + 1
        """, (user_id, usage_date(), kind))

        db.commit()

    # ---------------- database initialization ----------------

    def init_db():
        with open(
            os.path.join(os.path.dirname(__file__), "schema.sql"),
            encoding="utf-8"
        ) as f:

            db = sqlite3.connect(app.config["DATABASE"])

            try:
                db.executescript(f.read())

                table_info = db.execute(
                    "SELECT sql FROM sqlite_master "
                    "WHERE type='table' AND name='users'"
                ).fetchone()

                if table_info and "'admin'" not in table_info[0]:
                    db.execute("PRAGMA foreign_keys = OFF")
                    db.execute("BEGIN")

                    db.execute("""
                        CREATE TABLE users_new (
                            user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                            full_name TEXT NOT NULL,
                            email TEXT NOT NULL UNIQUE,
                            password_hash TEXT NOT NULL,
                            plan TEXT NOT NULL DEFAULT 'free'
                                CHECK (plan IN ('free', 'premium', 'admin')),
                            created_at TEXT NOT NULL DEFAULT (datetime('now'))
                        )
                    """)

                    db.execute("""
                        INSERT INTO users_new
                        (user_id, full_name, email, password_hash, plan, created_at)
                        SELECT user_id, full_name, email, password_hash, plan, created_at
                        FROM users
                    """)

                    db.execute("DROP TABLE users")
                    db.execute("ALTER TABLE users_new RENAME TO users")
                    db.commit()

                    db.execute("PRAGMA foreign_keys = ON")

                columns = {
                    row[1] for row in
                    db.execute("PRAGMA table_info(users)").fetchall()
                }

                if "plan" not in columns:
                    db.execute(
                        "ALTER TABLE users "
                        "ADD COLUMN plan TEXT NOT NULL DEFAULT 'free'"
                    )

                if "is_active" not in columns:
                    db.execute("""
                        ALTER TABLE users
                        ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1
                    """)

                if "session_version" not in columns:
                    db.execute("""
                        ALTER TABLE users
                        ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0
                    """)

                db.execute("""
                    CREATE TABLE IF NOT EXISTS daily_usage (
                        user_id INTEGER NOT NULL,
                        usage_date TEXT NOT NULL,
                        usage_type TEXT NOT NULL
                            CHECK (usage_type IN ('upload', 'forecast')),
                        usage_count INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (user_id, usage_date, usage_type),
                        FOREIGN KEY (user_id)
                            REFERENCES users(user_id) ON DELETE CASCADE
                    )
                """)

                db.commit()

                print("DATABASE MIGRATION CHECK COMPLETED.")

            finally:
                db.close()

    init_db()

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            error = None
            if not name or len(name) > 100:
                error = "Please enter your name (up to 100 characters)."
            elif "@" not in email or "." not in email or len(email) > 120:
                error = "Please enter a valid email address."
            elif len(password) < 8:
                error = "Password must be at least 8 characters long."
            if error is None:
                try:
                    db = get_db()

                    admin_emails = {
                        item.strip().lower()
                        for item in os.environ.get("ADMIN_EMAILS", "").split(",")
                        if item.strip()
                    }

                    assigned_plan = "admin" if email.strip().lower() in admin_emails else "free"

                    db.execute(
                        "INSERT INTO users (full_name, email, password_hash, plan) "
                        "VALUES (?, ?, ?, ?)",
                        (name, email, generate_password_hash(password), assigned_plan)
                    )
                    db.commit()
                    flash("Registration successful. Please log in.", "success")
                    return redirect(url_for("login"))
                except sqlite3.IntegrityError:
                    error = "This email is already registered."
            flash(error, "danger")
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            user = get_db().execute(
                "SELECT * FROM users WHERE email = ?",
                (email,)
            ).fetchone()

            if user and check_password_hash(user["password_hash"], password):

                if user["is_active"] == 0:
                    flash(
                        "Your account has been blocked. Please contact the administrator.",
                        "danger"
                    )
                    return render_template("login.html")

                session.clear()
                session["user_id"] = user["user_id"]
                session["user_name"] = user["full_name"]
                session["session_version"] = user["session_version"]

                return redirect(url_for("dashboard"))

            flash("Invalid email or password.", "danger")

        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/plans")
    @login_required
    def plans():
        return render_template("plans.html", status=membership_status(session["user_id"]))

# ---------------- upload ----------------
    @app.route("/upload", methods=["GET", "POST"])
    @login_required
    def upload():
        if request.method == "POST":
            if not quota_available(session["user_id"], "upload"):
                flash("You have used all 5 free CSV uploads for today. Upgrade to Premium for unlimited uploads.", "warning")
                return redirect(url_for("plans"))

            file = request.files.get("file")
            if not file or file.filename == "":
                flash("Please choose a CSV file.", "danger")
                return render_template("upload.html")

            if not allowed_file(file.filename):
                flash("Only .csv files are allowed.", "danger")
                return render_template("upload.html")

            original = secure_filename(file.filename) or "upload.csv"
            stored = f"{session['user_id']}_{uuid.uuid4().hex}.csv"
            path = os.path.join(app.config["UPLOAD_FOLDER"], stored)
            file.save(path)

            try:
                clean, report = load_and_clean(path)
            except DataValidationError as exc:
                os.remove(path)
                flash(str(exc), "danger")
                return render_template("upload.html")

            db = get_db()
            cur = db.execute(
                "INSERT INTO datasets (user_id, original_filename, stored_filename, rows_uploaded,"
                " rows_after_clean, quality_report) VALUES (?, ?, ?, ?, ?, ?)",
                (session["user_id"], original, stored, report["rows_uploaded"],
                 report["rows_after_clean"], json.dumps(report)))
            db.commit()

            record_usage(session["user_id"], "upload")
            flash("File uploaded and validated.", "success")

            preview = clean.head(10).copy()
            preview["Date"] = preview["Date"].dt.strftime("%Y-%m-%d")

            return render_template(
                "upload.html",
                report=report,
                dataset_id=cur.lastrowid,
                preview_cols=list(preview.columns),
                preview_rows=preview.values.tolist(),
                status=membership_status(session["user_id"])
            )

        return render_template(
            "upload.html",
            status=membership_status(session["user_id"])
        )  


# ---------------- dashboard ----------------
    @app.route("/dashboard")
    @login_required
    def dashboard():
        db = get_db()
        datasets = db.execute(
            "SELECT * FROM datasets WHERE user_id = ? ORDER BY dataset_id DESC",
            (session["user_id"],)).fetchall()
        selected = request.args.get("dataset_id", type=int)
        if selected is None and datasets:
            selected = datasets[0]["dataset_id"]
        context = {"datasets": datasets, "selected": selected, "summary": None}
        if selected:
            row = get_own_dataset(selected)
            clean, _ = load_and_clean(dataset_path(row))
            start = request.args.get("start")
            end = request.args.get("end")
            if start:
                clean = clean[clean["Date"] >= pd.to_datetime(start, errors="coerce")]
            if end:
                clean = clean[clean["Date"] <= pd.to_datetime(end, errors="coerce")]
            if clean.empty:
                flash("No rows in the selected date range.", "warning")
            else:
                summary, breakdowns, daily = build_analytics(clean)
                chart = {"dates": daily["Date"].dt.strftime("%Y-%m-%d").tolist(),
                         "sales": [round(float(v), 2) for v in daily["Sales"]],
                         "breakdowns": breakdowns}
                context.update(summary=summary, chart_json=json.dumps(chart),
                               start=start or "", end=end or "")
                try:
                    context["segments"] = segment_customers(clean)
                except ForecastError:
                    context["segments"] = None
        return render_template("dashboard.html", **context)

# ---------------- admin dashboard ----------------
    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        db = get_db()

        total_users = db.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        free_users = db.execute(
            "SELECT COUNT(*) FROM users WHERE plan = 'free'"
        ).fetchone()[0]

        premium_users = db.execute(
            "SELECT COUNT(*) FROM users WHERE plan = 'premium'"
        ).fetchone()[0]

        admin_users = db.execute(
            "SELECT COUNT(*) FROM users WHERE plan = 'admin'"
        ).fetchone()[0]

        total_datasets = db.execute(
            "SELECT COUNT(*) FROM datasets"
        ).fetchone()[0]

        total_forecasts = db.execute(
            "SELECT COUNT(*) FROM forecasts"
        ).fetchone()[0]

        stats = {
            "total_users": total_users,
            "free_users": free_users,
            "premium_users": premium_users,
            "admin_users": admin_users,
            "total_datasets": total_datasets,
            "total_forecasts": total_forecasts
        }

        return render_template("admin/dashboard.html", stats=stats)

    # ---------------- admin user management ----------------
    @app.route("/admin/users")
    @admin_required
    def admin_users():
        db = get_db()

        search = request.args.get("search", "").strip()

        if search:
            users = db.execute("""
                SELECT user_id, full_name, email, plan,
                       is_active, created_at
                FROM users
                WHERE full_name LIKE ? OR email LIKE ?
                ORDER BY user_id ASC
            """, (f"%{search}%", f"%{search}%")).fetchall()
        else:
            users = db.execute("""
                SELECT user_id, full_name, email, plan,
                       is_active, created_at
                FROM users
                ORDER BY user_id ASC
            """).fetchall()

        return render_template(
            "admin/users.html",
            users=users,
            search=search
        )

    # ---------------- block / unblock users ----------------
    @app.route("/admin/users/<int:user_id>/toggle-status", methods=["POST"])
    @admin_required
    def toggle_user_status(user_id):
        db = get_db()

        # Prevent admin from changing their own account.
        if user_id == session["user_id"]:
            flash("You cannot block your own account.", "danger")
            return redirect(url_for("admin_users"))

        user = db.execute(
            "SELECT user_id, plan, is_active FROM users WHERE user_id = ?",
            (user_id,)
        ).fetchone()

        if user is None:
            abort(404)

        # Protect other admin accounts.
        if user["plan"] == "admin":
            flash("Admin accounts cannot be blocked.", "danger")
            return redirect(url_for("admin_users"))

        new_status = 0 if user["is_active"] == 1 else 1

        db.execute(
            "UPDATE users SET is_active = ?, session_version = session_version + 1 "
            "WHERE user_id = ?",
            (new_status, user_id)
        )

        db.commit()

        if new_status == 0:
            flash("User account blocked successfully.", "success")
        else:
            flash("User account unblocked successfully.", "success")

        return redirect(url_for("admin_users"))

    # ---------------- forecast ----------------
    @app.route("/forecast/<int:dataset_id>", methods=["GET", "POST"])
    @login_required
    def forecast(dataset_id):
        row = get_own_dataset(dataset_id)
        if request.method == "POST":
            if not quota_available(session["user_id"], "forecast"):
                flash("You have used all 5 free forecasts for today. Upgrade to Premium for unlimited forecasts.", "warning")
                return redirect(url_for("plans"))
            horizon = request.form.get("horizon", type=int)
            if horizon is None or not 1 <= horizon <= app.config["MAX_FORECAST_DAYS"]:
                flash(f"Horizon must be between 1 and {app.config['MAX_FORECAST_DAYS']} days.", "danger")
                return redirect(url_for("forecast", dataset_id=dataset_id))
            try:
                clean, rep = load_and_clean(dataset_path(row))
                daily = to_daily_series(clean)
                result = run_forecast(daily, horizon, app.config["MIN_ROWS_FOR_FORECAST"])
            except (DataValidationError, ForecastError) as exc:
                flash(str(exc), "danger")
                return redirect(url_for("forecast", dataset_id=dataset_id))
            db = get_db()
            m, b = result["metrics"], result["baseline"]
            cur = db.execute(
                "INSERT INTO forecasts (dataset_id, user_id, model_name, horizon_days, mae, rmse,"
                " mape, baseline_mae, baseline_rmse, details) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (dataset_id, session["user_id"], result["model_name"], horizon, m["mae"],
                 m["rmse"], m["mape"], b["mae"], b["rmse"],
                 json.dumps({"test": result["test"], "train_days": result["train_days"],
                             "test_days": result["test_days"]})))
            fid = cur.lastrowid
            db.executemany(
                "INSERT INTO forecast_results (forecast_id, forecast_date, predicted_sales)"
                " VALUES (?,?,?)",
                [(fid, d, p) for d, p in zip(result["forecast"]["dates"],
                                             result["forecast"]["predicted"])])
            db.commit()
            record_usage(session["user_id"], "forecast")
            return redirect(url_for("forecast_result", forecast_id=fid))
        return render_template("forecast.html", dataset=row, result=None)

    @app.route("/forecast/result/<int:forecast_id>")
    @login_required
    def forecast_result(forecast_id):
        db = get_db()
        f = db.execute("SELECT * FROM forecasts WHERE forecast_id = ? AND user_id = ?",
                       (forecast_id, session["user_id"])).fetchone()
        if f is None:
            abort(404)
        rows = db.execute(
            "SELECT forecast_date, predicted_sales FROM forecast_results WHERE forecast_id = ?"
            " ORDER BY forecast_date", (forecast_id,)).fetchall()
        dataset = get_own_dataset(f["dataset_id"])
        clean, _ = load_and_clean(dataset_path(dataset))
        daily = to_daily_series(clean).tail(90)
        chart = {
            "history_dates": daily["Date"].dt.strftime("%Y-%m-%d").tolist(),
            "history": [round(float(v), 2) for v in daily["Sales"]],
            "forecast_dates": [r["forecast_date"] for r in rows],
            "forecast": [round(r["predicted_sales"], 2) for r in rows],
            "details": json.loads(f["details"]),
        }
        return render_template("forecast.html", dataset=dataset, result=f, rows=rows,
                               chart_json=json.dumps(chart))

    @app.route("/forecast/download/<int:forecast_id>")
    @login_required
    def download_forecast(forecast_id):
        db = get_db()
        f = db.execute("SELECT * FROM forecasts WHERE forecast_id = ? AND user_id = ?",
                       (forecast_id, session["user_id"])).fetchone()
        if f is None:
            abort(404)
        rows = db.execute(
            "SELECT forecast_date, predicted_sales FROM forecast_results WHERE forecast_id = ?"
            " ORDER BY forecast_date", (forecast_id,)).fetchall()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["# Model", f["model_name"]])
        w.writerow(["# MAE", f["mae"], "RMSE", f["rmse"], "MAPE", f["mape"]])
        w.writerow(["Date", "Predicted_Sales"])
        for r in rows:
            w.writerow([r["forecast_date"], round(r["predicted_sales"], 2)])
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition":
                                 f"attachment; filename=forecast_{forecast_id}.csv"})

    # ---------------- history & delete ----------------
    @app.route("/history")
    @login_required
    def history():
        forecasts = get_db().execute(
            "SELECT f.*, d.original_filename FROM forecasts f JOIN datasets d"
            " ON f.dataset_id = d.dataset_id WHERE f.user_id = ? ORDER BY f.forecast_id DESC",
            (session["user_id"],)).fetchall()
        return render_template("history.html", forecasts=forecasts)

    @app.route("/dataset/<int:dataset_id>/delete", methods=["POST"])
    @login_required
    def delete_dataset(dataset_id):
        row = get_own_dataset(dataset_id)
        path = dataset_path(row)
        db = get_db()
        db.execute("DELETE FROM datasets WHERE dataset_id = ?", (dataset_id,))
        db.commit()
        if os.path.exists(path):
            os.remove(path)
        flash("Dataset and its forecasts were deleted.", "info")
        return redirect(url_for("dashboard"))

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, message=getattr(e, "description", "Bad request.")), 400

    @app.errorhandler(413)
    def too_large(_e):
        return render_template("error.html", code=413, message="File is too large (limit 5 MB)."), 413

    @app.errorhandler(500)
    def server_error(_e):
        return render_template("error.html", code=500,
                               message="Something went wrong. Please try again."), 500

    return app


if __name__ == "__main__":
    create_app().run(debug=False)
