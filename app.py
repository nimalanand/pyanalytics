from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

import pandas as pd
from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "leadership360.db"

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-me-in-production")

STATEMENTS = {
    "S1": "When faced with uncertainty, makes timely decisions after weighing risks and alternatives",
    "S2": "Sponsors and champions ideas and service improvements that deliver value or enable growth",
    "S3": "Demonstrates personal ownership for delivering on commitments, especially under challenging conditions",
    "S4": "Partners with clients to own complex problem-solving, applying expertise, technology, and AI to deliver resilient outcomes",
    "S5": "Seeks customer perspectives and adapts decisions to address real client challenges",
    "S6": "Creates an environment where people feel safe to speak up, challenge ideas, and take ownership",
    "S7": "Ensures fair, transparent access to stretch opportunities, development, and recognition based on merit",
    "S8": "Supports individuals in shaping their development and career direction around their strengths and aspirations",
    "S9": "Encourages entrepreneurial thinking by enabling people to surface ideas and experiment",
    "S10": "Makes decisions guided by facts, fairness, and organizational values, beyond personal interests",
    "S11": "Contributes resources and expertise to support peers and advance organizational goals",
}

BWS_SETS = {
    "A": ["S3", "S2", "S6", "S10"],
    "B": ["S4", "S5", "S9", "S11"],
    "C": ["S1", "S8", "S7", "S2"],
    "D": ["S6", "S4", "S3", "S9"],
}


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_: object) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            emp_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            function_name TEXT,
            role TEXT NOT NULL CHECK(role IN ('admin','giver','recipient')),
            password_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS relationships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            giver_emp_id TEXT NOT NULL,
            recipient_emp_id TEXT NOT NULL,
            class_desc TEXT NOT NULL,
            UNIQUE(giver_emp_id, recipient_emp_id),
            FOREIGN KEY(giver_emp_id) REFERENCES users(emp_id),
            FOREIGN KEY(recipient_emp_id) REFERENCES users(emp_id)
        );

        CREATE TABLE IF NOT EXISTS likert_responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            giver_emp_id TEXT NOT NULL,
            recipient_emp_id TEXT NOT NULL,
            submitted INTEGER DEFAULT 0,
            updated_at TEXT,
            UNIQUE(giver_emp_id, recipient_emp_id)
        );

        CREATE TABLE IF NOT EXISTS likert_items (
            response_id INTEGER NOT NULL,
            statement_code TEXT NOT NULL,
            rating INTEGER,
            PRIMARY KEY(response_id, statement_code)
        );

        CREATE TABLE IF NOT EXISTS bws_responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            giver_emp_id TEXT NOT NULL,
            recipient_emp_id TEXT NOT NULL,
            submitted INTEGER DEFAULT 0,
            updated_at TEXT,
            UNIQUE(giver_emp_id, recipient_emp_id)
        );

        CREATE TABLE IF NOT EXISTS bws_choices (
            response_id INTEGER NOT NULL,
            set_code TEXT NOT NULL,
            statement_code TEXT NOT NULL,
            choice TEXT CHECK(choice IN ('M','L')),
            PRIMARY KEY(response_id, set_code, statement_code)
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    db.commit()

    admin_id = os.getenv("ADMIN_EMP_ID", "ADMIN001")
    admin_name = os.getenv("ADMIN_NAME", "Program Administrator")
    admin_pwd_hash = generate_password_hash(admin_id)
    db.execute(
        """
        INSERT INTO users(emp_id, name, role, function_name, password_hash)
        VALUES(?,?,?,?,?)
        ON CONFLICT(emp_id) DO NOTHING
        """,
        (admin_id, admin_name, "admin", "Administration", admin_pwd_hash),
    )
    db.execute(
        "INSERT INTO settings(key, value) VALUES('program_end_date','') ON CONFLICT(key) DO NOTHING"
    )
    db.commit()


def login_required(role: str | None = None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user" not in session:
                return redirect(url_for("login"))
            if role and session.get("role") != role:
                flash("Unauthorized.", "error")
                return redirect(url_for("dashboard"))
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def session_closed() -> bool:
    db = get_db()
    row = db.execute("SELECT value FROM settings WHERE key='program_end_date'").fetchone()
    if not row or not row["value"]:
        return False
    end_date = datetime.fromisoformat(row["value"])
    return datetime.now() > end_date


@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        emp_id = request.form.get("emp_id", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE emp_id=?", (emp_id,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user"] = user["emp_id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            return redirect(url_for("dashboard"))
        flash("Invalid credentials", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required()
def dashboard():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    db = get_db()
    rels = db.execute(
        """
        SELECT r.recipient_emp_id, u.name, r.class_desc,
               COALESCE(l.submitted,0) likert_submitted,
               COALESCE(b.submitted,0) bws_submitted
        FROM relationships r
        JOIN users u ON u.emp_id = r.recipient_emp_id
        LEFT JOIN likert_responses l ON l.giver_emp_id=r.giver_emp_id AND l.recipient_emp_id=r.recipient_emp_id
        LEFT JOIN bws_responses b ON b.giver_emp_id=r.giver_emp_id AND b.recipient_emp_id=r.recipient_emp_id
        WHERE r.giver_emp_id=?
        ORDER BY u.name
        """,
        (session["user"],),
    ).fetchall()
    return render_template("dashboard.html", rels=rels, closed=session_closed())


@app.route("/likert/<recipient_id>", methods=["GET", "POST"])
@login_required()
def likert(recipient_id: str):
    if session_closed():
        flash("Feedback window is closed.", "error")
        return redirect(url_for("dashboard"))

    db = get_db()
    rel = db.execute(
        "SELECT 1 FROM relationships WHERE giver_emp_id=? AND recipient_emp_id=?",
        (session["user"], recipient_id),
    ).fetchone()
    if not rel:
        flash("Recipient not mapped.", "error")
        return redirect(url_for("dashboard"))

    row = db.execute(
        "SELECT * FROM likert_responses WHERE giver_emp_id=? AND recipient_emp_id=?",
        (session["user"], recipient_id),
    ).fetchone()
    if not row:
        db.execute(
            "INSERT INTO likert_responses(giver_emp_id, recipient_emp_id, updated_at) VALUES(?,?,?)",
            (session["user"], recipient_id, now_iso()),
        )
        db.commit()
        row = db.execute(
            "SELECT * FROM likert_responses WHERE giver_emp_id=? AND recipient_emp_id=?",
            (session["user"], recipient_id),
        ).fetchone()

    if row["submitted"]:
        flash("Form already submitted and locked.", "info")

    if request.method == "POST" and not row["submitted"]:
        action = request.form.get("action")
        ratings = {code: request.form.get(code) for code in STATEMENTS}
        for code, val in ratings.items():
            db.execute(
                "INSERT INTO likert_items(response_id, statement_code, rating) VALUES(?,?,?) "
                "ON CONFLICT(response_id, statement_code) DO UPDATE SET rating=excluded.rating",
                (row["id"], code, int(val) if val else None),
            )
        submit = action == "submit"
        if submit and any(not ratings[c] for c in STATEMENTS):
            flash("All questions must be answered before submitting.", "error")
        else:
            db.execute(
                "UPDATE likert_responses SET submitted=?, updated_at=? WHERE id=?",
                (1 if submit else 0, now_iso(), row["id"]),
            )
            db.commit()
            flash("Likert form submitted." if submit else "Likert form saved.", "success")
            return redirect(url_for("dashboard"))
        db.commit()

    items = {
        r["statement_code"]: r["rating"]
        for r in db.execute("SELECT statement_code, rating FROM likert_items WHERE response_id=?", (row["id"],)).fetchall()
    }
    recipient = db.execute("SELECT name FROM users WHERE emp_id=?", (recipient_id,)).fetchone()
    return render_template(
        "likert.html",
        recipient=recipient["name"],
        recipient_id=recipient_id,
        statements=STATEMENTS,
        ratings=items,
        submitted=row["submitted"],
    )


@app.route("/bws/<recipient_id>/<set_code>", methods=["GET", "POST"])
@login_required()
def bws(recipient_id: str, set_code: str):
    if session_closed():
        flash("Feedback window is closed.", "error")
        return redirect(url_for("dashboard"))

    sets = list(BWS_SETS.keys())
    if set_code not in BWS_SETS:
        return redirect(url_for("bws", recipient_id=recipient_id, set_code=sets[0]))

    db = get_db()
    rel = db.execute(
        "SELECT 1 FROM relationships WHERE giver_emp_id=? AND recipient_emp_id=?",
        (session["user"], recipient_id),
    ).fetchone()
    if not rel:
        flash("Recipient not mapped.", "error")
        return redirect(url_for("dashboard"))

    row = db.execute(
        "SELECT * FROM bws_responses WHERE giver_emp_id=? AND recipient_emp_id=?",
        (session["user"], recipient_id),
    ).fetchone()
    if not row:
        db.execute(
            "INSERT INTO bws_responses(giver_emp_id, recipient_emp_id, updated_at) VALUES(?,?,?)",
            (session["user"], recipient_id, now_iso()),
        )
        db.commit()
        row = db.execute(
            "SELECT * FROM bws_responses WHERE giver_emp_id=? AND recipient_emp_id=?",
            (session["user"], recipient_id),
        ).fetchone()

    if request.method == "POST" and not row["submitted"]:
        most = request.form.get("most")
        least = request.form.get("least")
        if most == least or not most or not least:
            flash("Select one Most and one Least statement.", "error")
        else:
            for statement in BWS_SETS[set_code]:
                choice = "M" if statement == most else "L" if statement == least else None
                db.execute(
                    "INSERT INTO bws_choices(response_id, set_code, statement_code, choice) VALUES(?,?,?,?) "
                    "ON CONFLICT(response_id, set_code, statement_code) DO UPDATE SET choice=excluded.choice",
                    (row["id"], set_code, statement, choice),
                )
            db.execute("UPDATE bws_responses SET updated_at=? WHERE id=?", (now_iso(), row["id"]))
            db.commit()
            if request.form.get("action") == "submit":
                filled_sets = db.execute(
                    "SELECT set_code, SUM(CASE WHEN choice='M' THEN 1 ELSE 0 END) m, SUM(CASE WHEN choice='L' THEN 1 ELSE 0 END) l "
                    "FROM bws_choices WHERE response_id=? GROUP BY set_code",
                    (row["id"],),
                ).fetchall()
                complete = len(filled_sets) == 4 and all(fs["m"] == 1 and fs["l"] == 1 for fs in filled_sets)
                if complete:
                    db.execute("UPDATE bws_responses SET submitted=1, updated_at=? WHERE id=?", (now_iso(), row["id"]))
                    db.commit()
                    flash("BWS form submitted.", "success")
                    return redirect(url_for("dashboard"))
                flash("Complete all four sets before submit.", "error")
            else:
                idx = sets.index(set_code)
                if idx < len(sets) - 1:
                    return redirect(url_for("bws", recipient_id=recipient_id, set_code=sets[idx + 1]))

    recipient = db.execute("SELECT name FROM users WHERE emp_id=?", (recipient_id,)).fetchone()
    existing = {
        r["statement_code"]: r["choice"]
        for r in db.execute(
            "SELECT statement_code, choice FROM bws_choices WHERE response_id=? AND set_code=?",
            (row["id"], set_code),
        ).fetchall()
    }
    return render_template(
        "bws.html",
        recipient=recipient["name"],
        recipient_id=recipient_id,
        set_code=set_code,
        sets=sets,
        statements=[(c, STATEMENTS[c]) for c in BWS_SETS[set_code]],
        existing=existing,
        submitted=row["submitted"],
    )


@app.route("/admin", methods=["GET", "POST"])
@login_required("admin")
def admin():
    db = get_db()
    if request.method == "POST":
        if "mapping_csv" in request.files:
            f = request.files["mapping_csv"]
            if not f.filename:
                flash("Select a CSV file.", "error")
            else:
                df = pd.read_csv(f)
                normalized = {c.lower().strip().replace(" ", "_"): c for c in df.columns}
                required = [
                    "giver_employee_id",
                    "giver_name",
                    "recipient_employee_id",
                    "recipient_name",
                    "recipient_function_name",
                    "feedback_giver_class",
                ]
                missing = [c for c in required if c not in normalized]
                if missing:
                    flash(f"Missing columns: {', '.join(missing)}", "error")
                else:
                    for _, row in df.iterrows():
                        giver_id = str(row[normalized["giver_employee_id"]]).strip()
                        giver_name = str(row[normalized["giver_name"]]).strip()
                        rec_id = str(row[normalized["recipient_employee_id"]]).strip()
                        rec_name = str(row[normalized["recipient_name"]]).strip()
                        rec_func = str(row[normalized["recipient_function_name"]]).strip()
                        class_desc = str(row[normalized["feedback_giver_class"]]).strip()
                        if not giver_id or not rec_id:
                            continue
                        db.execute(
                            "INSERT INTO users(emp_id,name,function_name,role,password_hash) VALUES(?,?,?,?,?) "
                            "ON CONFLICT(emp_id) DO UPDATE SET name=excluded.name, function_name=excluded.function_name",
                            (giver_id, giver_name, "N/A", "giver", generate_password_hash(giver_id)),
                        )
                        db.execute(
                            "INSERT INTO users(emp_id,name,function_name,role,password_hash) VALUES(?,?,?,?,?) "
                            "ON CONFLICT(emp_id) DO UPDATE SET name=excluded.name, function_name=excluded.function_name",
                            (rec_id, rec_name, rec_func, "recipient", generate_password_hash(rec_id)),
                        )
                        db.execute(
                            "INSERT INTO relationships(giver_emp_id, recipient_emp_id, class_desc) VALUES(?,?,?) "
                            "ON CONFLICT(giver_emp_id, recipient_emp_id) DO UPDATE SET class_desc=excluded.class_desc",
                            (giver_id, rec_id, class_desc),
                        )
                    db.commit()
                    flash("CSV mapping imported successfully.", "success")
        elif "program_end_date" in request.form:
            dt = request.form["program_end_date"].strip()
            try:
                value = datetime.fromisoformat(dt).isoformat() if dt else ""
                db.execute("UPDATE settings SET value=? WHERE key='program_end_date'", (value,))
                db.commit()
                flash("Program end date updated.", "success")
            except ValueError:
                flash("Invalid date format.", "error")

    end_date = db.execute("SELECT value FROM settings WHERE key='program_end_date'").fetchone()["value"]
    stats = db.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM users WHERE role='giver') AS givers,
          (SELECT COUNT(*) FROM users WHERE role='recipient') AS recipients,
          (SELECT COUNT(*) FROM relationships) AS mappings,
          (SELECT COUNT(*) FROM likert_responses WHERE submitted=1) AS likert_submitted,
          (SELECT COUNT(*) FROM bws_responses WHERE submitted=1) AS bws_submitted
        """
    ).fetchone()
    return render_template("admin.html", end_date=end_date, stats=stats)


@app.route("/admin/export/<kind>")
@login_required("admin")
def export(kind: str):
    db = get_db()
    if kind == "likert":
        query = (
            "SELECT r.giver_emp_id, gu.name giver_name, r.recipient_emp_id, ru.name recipient_name, ru.function_name recipient_function_name, "
            "rel.class_desc feedback_giver_class, i.statement_code, i.rating "
            "FROM likert_responses r "
            "JOIN users gu ON gu.emp_id=r.giver_emp_id "
            "JOIN users ru ON ru.emp_id=r.recipient_emp_id "
            "JOIN relationships rel ON rel.giver_emp_id=r.giver_emp_id AND rel.recipient_emp_id=r.recipient_emp_id "
            "LEFT JOIN likert_items i ON i.response_id=r.id "
            "WHERE r.submitted=1"
        )
        df = pd.read_sql_query(query, db)
        if not df.empty:
            df = df.pivot_table(
                index=[
                    "giver_emp_id",
                    "giver_name",
                    "recipient_emp_id",
                    "recipient_name",
                    "recipient_function_name",
                    "feedback_giver_class",
                ],
                columns="statement_code",
                values="rating",
                aggfunc="first",
            ).reset_index()
        file_path = BASE_DIR / "likert_output.xlsx"
        df.to_excel(file_path, index=False)
    elif kind == "bws":
        query = (
            "SELECT r.giver_emp_id, gu.name giver_name, r.recipient_emp_id, ru.name recipient_name, ru.function_name recipient_function_name, "
            "rel.class_desc feedback_giver_class, c.set_code, c.statement_code, c.choice "
            "FROM bws_responses r "
            "JOIN users gu ON gu.emp_id=r.giver_emp_id "
            "JOIN users ru ON ru.emp_id=r.recipient_emp_id "
            "JOIN relationships rel ON rel.giver_emp_id=r.giver_emp_id AND rel.recipient_emp_id=r.recipient_emp_id "
            "LEFT JOIN bws_choices c ON c.response_id=r.id "
            "WHERE r.submitted=1"
        )
        df = pd.read_sql_query(query, db)
        if not df.empty:
            df["set_statement"] = df["set_code"] + "_" + df["statement_code"]
            df = df.pivot_table(
                index=[
                    "giver_emp_id",
                    "giver_name",
                    "recipient_emp_id",
                    "recipient_name",
                    "recipient_function_name",
                    "feedback_giver_class",
                ],
                columns="set_statement",
                values="choice",
                aggfunc="first",
            ).reset_index()
        file_path = BASE_DIR / "bws_output.xlsx"
        df.to_excel(file_path, index=False)
    else:
        return redirect(url_for("admin"))

    return send_file(file_path, as_attachment=True)


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)
