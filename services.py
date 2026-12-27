"""Business rules: validation, balances, contributions and the audit trail."""
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from flask import current_app

from .db import get_db

KAMPALA = timezone(timedelta(hours=3))  # Uganda has no daylight saving.

# --- DEMO ASSUMPTIONS: confirm with the family (docs/QUESTIONS.md) ---
MIN_AMOUNT = 5_000
MAX_AMOUNT = 5_000_000
SUGGESTED_MONTHLY = 50_000

STATUSES = ("pending", "confirmed", "rejected", "reversed")
TRANSITIONS = {
    "pending": ("confirmed", "rejected"),
    "confirmed": ("reversed",),
    "rejected": (),
    "reversed": (),
}
ADMIN_METHODS = ("Cash", "Bank deposit", "Mobile money sent outside this app")
DEMO_METHOD = "Simulated (demo)"


class Invalid(ValueError):
    """A message that is safe to show to the person."""


DEMO_USERNAMES = ("admin", "grace", "daniel", "miriam", "peter", "sarah", "joseph")


def is_protected(username):
    return current_app.config["PUBLIC_DEMO"] and username.lower() in DEMO_USERNAMES


def today():
    return datetime.now(KAMPALA).date()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def format_ugx(value):
    return f"UGX {value:,}"


def nice_date(value):
    d = date.fromisoformat(value[:10])
    return f"{d.day} {d:%b %Y}"


def local_time(value):
    d = datetime.fromisoformat(value).astimezone(KAMPALA)
    return f"{d.day} {d:%b %Y, %H:%M} EAT"


def parse_amount(text, minimum=MIN_AMOUNT, maximum=MAX_AMOUNT):
    cleaned = (text or "").replace(",", "").replace(" ", "")
    if not re.fullmatch(r"[0-9]{1,10}", cleaned):
        raise Invalid("Enter the amount in whole shillings, using numbers only.")
    amount = int(cleaned)
    if not minimum <= amount <= maximum:
        raise Invalid(f"Amount must be between {format_ugx(minimum)} and {format_ugx(maximum)}.")
    return amount


def parse_date(text, future_ok=False):
    try:
        value = date.fromisoformat((text or "").strip())
    except ValueError:
        raise Invalid("Enter a valid date.")
    if value.year < 2000 or value.year > 2100:
        raise Invalid("The date is out of range.")
    if not future_ok and value > today():
        raise Invalid("The date cannot be in the future.")
    return value.isoformat()


def clean_text(text, label, minimum=0, maximum=200):
    value = " ".join((text or "").split())
    if not minimum <= len(value) <= maximum:
        raise Invalid(f"{label} must be {minimum} to {maximum} characters.")
    return value


def clean_username(text):
    value = (text or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,30}", value):
        raise Invalid("Username: 3 to 30 letters, numbers, dots, dashes or underscores.")
    return value


def clean_password(password, username):
    password = password or ""
    if not 10 <= len(password) <= 128:
        raise Invalid("Password must be 10 to 128 characters.")
    if username.lower() in password.lower():
        raise Invalid("Password must not contain the username.")
    return password


def audit(conn, actor, action, target, details=""):
    conn.execute(
        "INSERT INTO audit_log (at, actor_id, actor_name, action, target, details)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (now(), actor["id"], actor["full_name"], action, target, details),
    )


def add_contribution(conn, *, member_id, amount, on_date, method, status, origin,
                     actor_id, note="", token=None):
    ref = f"DEMO-OF-{on_date[:4]}-{secrets.token_hex(4).upper()}"
    stamp = now()
    conn.execute(
        "INSERT INTO contributions (member_id, amount, contribution_date, method, status,"
        " receipt_ref, note, origin, request_token, created_by, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (member_id, amount, on_date, method, status, ref, note, origin, token,
         actor_id, stamp, stamp),
    )
    return ref


def member_totals(member_id):
    row = get_db().execute(
        "SELECT COALESCE(SUM(CASE WHEN status='confirmed' THEN amount END),0) AS confirmed,"
        " COALESCE(SUM(CASE WHEN status='pending' THEN amount END),0) AS pending"
        " FROM contributions WHERE member_id = ?",
        (member_id,),
    ).fetchone()
    return row


def members_with_balances(query="", state=""):
    sql = (
        "SELECT u.id, u.full_name, u.username, u.relationship, u.role, u.is_active,"
        " COALESCE(SUM(CASE WHEN c.status='confirmed' THEN c.amount END),0) AS confirmed,"
        " COALESCE(SUM(CASE WHEN c.status='pending' THEN c.amount END),0) AS pending"
        " FROM users u LEFT JOIN contributions c ON c.member_id = u.id"
        " WHERE u.role = 'member'"
    )
    params = []
    if query:
        sql += " AND (instr(lower(u.full_name), ?) > 0 OR instr(lower(u.username), ?) > 0)"
        params += [query.lower()] * 2
    if state in ("active", "inactive"):
        sql += " AND u.is_active = ?"
        params.append(1 if state == "active" else 0)
    sql += " GROUP BY u.id ORDER BY u.full_name"
    return get_db().execute(sql, params).fetchall()


def find_contributions(member_id=None, status="", query="", start="", end="", limit=None):
    sql = (
        "SELECT c.*, u.full_name FROM contributions c JOIN users u ON u.id = c.member_id"
        " WHERE 1=1"
    )
    params = []
    if member_id:
        sql += " AND c.member_id = ?"
        params.append(member_id)
    if status in STATUSES:
        sql += " AND c.status = ?"
        params.append(status)
    if query:
        sql += (" AND (instr(lower(u.full_name), ?) > 0 OR instr(lower(c.receipt_ref), ?) > 0"
                " OR instr(lower(c.note), ?) > 0)")
        params += [query.lower()] * 3
    for value, op in ((start, ">="), (end, "<=")):
        if value:
            sql += f" AND c.contribution_date {op} ?"
            params.append(parse_date(value, future_ok=True))
    sql += " ORDER BY c.contribution_date DESC, c.id DESC"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return get_db().execute(sql, params).fetchall()


def group_goal():
    conn = get_db()
    goal = conn.execute("SELECT * FROM goal WHERE id = 1").fetchone()
    total = conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM contributions WHERE status='confirmed'"
    ).fetchone()[0]
    if not goal:
        return None, total
    return dict(goal, saved=total, percent=min(100, total * 100 // goal["target_amount"])), total
