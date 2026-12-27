import csv
import io
import sqlite3

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .. import security, services
from ..db import get_db, transaction
from ..security import login_required

bp = Blueprint("admin", __name__, url_prefix="/admin")
admin_only = login_required("admin")


@bp.route("/")
@admin_only
def dashboard():
    goal, total = services.group_goal()
    members = services.members_with_balances()
    pending = services.find_contributions(status="pending")
    return render_template(
        "admin/dashboard.html", goal=goal, total=total, members=members,
        member_count=sum(1 for m in members if m["is_active"]),
        inactive_count=sum(1 for m in members if not m["is_active"]),
        pending=pending, pending_total=sum(r["amount"] for r in pending),
        recent=services.find_contributions(limit=6))


# ---------- People ----------

@bp.route("/members")
@admin_only
def members():
    query = request.args.get("q", "").strip()[:80]
    state = request.args.get("state", "")
    admins = get_db().execute(
        "SELECT id, full_name, username, is_active FROM users WHERE role='admin'"
        " ORDER BY full_name").fetchall()
    return render_template("admin/members.html", query=query, state=state, admins=admins,
                           members=services.members_with_balances(query, state))


def get_user(user_id):
    user = get_db().execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not user:
        abort(404)
    return user


@bp.route("/members/new", methods=["GET", "POST"])
@admin_only
def member_new():
    error = None
    if request.method == "POST":
        f = request.form
        try:
            name = services.clean_text(f.get("full_name"), "Name", 2, 80)
            relationship = services.clean_text(f.get("relationship"), "Family relationship", 0, 40)
            username = services.clean_username(f.get("username"))
            password = services.clean_password(f.get("password"), username)
            role = f.get("role")
            if role not in ("member", "admin"):
                raise services.Invalid("Choose a role.")
            with transaction() as conn:
                conn.execute(
                    "INSERT INTO users (full_name, username, password_hash, role, relationship,"
                    " must_change_password, created_at) VALUES (?,?,?,?,?,1,?)",
                    (name, username, security.hash_password(password), role, relationship,
                     services.now()))
                services.audit(conn, g.user, "Added account", username, f"{name}; role {role}")
            flash(f"{name} was added. They must change the temporary password at first sign-in.", "ok")
            return redirect(url_for("admin.members"))
        except services.Invalid as e:
            error = str(e)
        except sqlite3.IntegrityError:
            error = "That username is already taken."
    return render_template("admin/member_form.html", user=None, error=error, form=request.form)


@bp.route("/members/<int:user_id>/edit", methods=["GET", "POST"])
@admin_only
def member_edit(user_id):
    user = get_user(user_id)
    error = None
    if request.method == "POST":
        f = request.form
        try:
            name = services.clean_text(f.get("full_name"), "Name", 2, 80)
            relationship = services.clean_text(f.get("relationship"), "Family relationship", 0, 40)
            username = services.clean_username(f.get("username"))
            active = 1 if f.get("is_active") == "1" else 0
            password = f.get("password", "")
            if password:
                password = services.clean_password(password, username)
            if user_id == g.user["id"] and (not active or password):
                raise services.Invalid(
                    "You cannot deactivate yourself here. Use 'Password' in the menu to change yours.")
            if services.is_protected(user["username"]) and (
                    password or not active or username != user["username"]):
                raise services.Invalid(
                    "On this shared demo, demo accounts keep their username, password and access.")
            changes = [
                f"{label}: {old!r} -> {new!r}" for label, old, new in (
                    ("name", user["full_name"], name),
                    ("username", user["username"], username),
                    ("relationship", user["relationship"], relationship),
                    ("active", bool(user["is_active"]), bool(active)),
                ) if old != new
            ]
            with transaction() as conn:
                conn.execute(
                    "UPDATE users SET full_name=?, username=?, relationship=?, is_active=? WHERE id=?",
                    (name, username, relationship, active, user_id))
                if active != user["is_active"]:
                    conn.execute("UPDATE users SET session_version=session_version+1 WHERE id=?",
                                 (user_id,))
                if password:
                    conn.execute(
                        "UPDATE users SET password_hash=?, must_change_password=1,"
                        " session_version=session_version+1 WHERE id=?",
                        (security.hash_password(password), user_id))
                    changes.append("password reset")
                if changes:
                    services.audit(conn, g.user, "Edited account", username, "; ".join(changes))
            flash("Changes saved." if changes else "Nothing changed.", "ok")
            return redirect(url_for("admin.members"))
        except services.Invalid as e:
            error = str(e)
        except sqlite3.IntegrityError:
            error = "That username is already taken."
    form = request.form if request.method == "POST" else dict(user)
    return render_template("admin/member_form.html", user=user, error=error, form=form)


# ---------- Contributions ----------

def filters():
    a = request.args
    return {
        "member_id": a.get("member_id", type=int),
        "status": a.get("status", ""),
        "query": a.get("q", "").strip()[:80],
        "start": a.get("start", ""),
        "end": a.get("end", ""),
    }


@bp.route("/contributions")
@admin_only
def contributions():
    f = filters()
    error, rows = None, []
    try:
        rows = services.find_contributions(**f)
    except services.Invalid as e:
        error = str(e)
    return render_template(
        "admin/contributions.html", rows=rows, f=f, error=error,
        members=services.members_with_balances(), transitions=services.TRANSITIONS,
        confirmed_total=sum(r["amount"] for r in rows if r["status"] == "confirmed"))


@bp.route("/contributions/new", methods=["GET", "POST"])
@admin_only
def contribution_new():
    error = None
    members = [m for m in services.members_with_balances() if m["is_active"]]
    if request.method == "POST":
        f = request.form
        try:
            member = next((m for m in members if str(m["id"]) == f.get("member_id")), None)
            if not member:
                raise services.Invalid("Choose an active member.")
            amount = services.parse_amount(f.get("amount"))
            on_date = services.parse_date(f.get("date"))
            method = f.get("method")
            if method not in services.ADMIN_METHODS:
                raise services.Invalid("Choose how the money was received.")
            status = f.get("status")
            if status not in ("pending", "confirmed"):
                raise services.Invalid("Choose pending or confirmed.")
            note = services.clean_text(f.get("note"), "Note", maximum=100)
            with transaction() as conn:
                ref = services.add_contribution(
                    conn, member_id=member["id"], amount=amount, on_date=on_date,
                    method=method, status=status, origin="admin", actor_id=g.user["id"], note=note)
                services.audit(conn, g.user, "Recorded contribution", ref,
                               f"{member['full_name']}; {services.format_ugx(amount)}; {status}")
            flash(f"Contribution recorded. Receipt {ref}.", "ok")
            return redirect(url_for("admin.contributions"))
        except services.Invalid as e:
            error = str(e)
    return render_template(
        "admin/contribution_form.html", members=members, error=error, form=request.form,
        methods=services.ADMIN_METHODS, today=services.today().isoformat())


@bp.route("/contributions/<int:cid>/status", methods=["POST"])
@admin_only
def contribution_status(cid):
    new = request.form.get("status", "")
    reason = request.form.get("reason", "")
    try:
        reason = services.clean_text(reason, "Reason", maximum=150)
        with transaction() as conn:
            row = conn.execute("SELECT * FROM contributions WHERE id=?", (cid,)).fetchone()
            if not row:
                abort(404)
            if new not in services.TRANSITIONS[row["status"]]:
                raise services.Invalid(f"A {row['status']} record cannot be changed to that status.")
            if new in ("rejected", "reversed") and len(reason) < 3:
                raise services.Invalid("Give a short reason when rejecting or reversing.")
            conn.execute(
                "UPDATE contributions SET status=?, status_reason=?, updated_at=? WHERE id=?",
                (new, reason, services.now(), cid))
            services.audit(conn, g.user, "Changed status", row["receipt_ref"],
                           f"{row['status']} -> {new}" + (f"; reason: {reason}" if reason else ""))
        flash(f"{row['receipt_ref']} is now {new}.", "ok")
    except services.Invalid as e:
        flash(str(e), "error")
    # Only return to our own pages.
    target = request.form.get("next", "")
    if target != url_for("admin.dashboard") and not (
            target.split("?")[0] == url_for("admin.contributions")):
        target = url_for("admin.contributions")
    return redirect(target)


# ---------- Goal, audit and reports ----------

@bp.route("/goal", methods=["GET", "POST"])
@admin_only
def goal():
    current, _ = services.group_goal()
    error = None
    if request.method == "POST":
        try:
            name = services.clean_text(request.form.get("name"), "Goal name", 3, 80)
            target = services.parse_amount(request.form.get("target"), 10_000, 1_000_000_000)
            by = services.parse_date(request.form.get("date"), future_ok=True)
            with transaction() as conn:
                conn.execute(
                    "INSERT INTO goal VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET"
                    " name=excluded.name, target_amount=excluded.target_amount,"
                    " target_date=excluded.target_date", (name, target, by))
                services.audit(conn, g.user, "Updated group goal", name,
                               f"{services.format_ugx(target)} by {by}")
            flash("Group goal saved.", "ok")
            return redirect(url_for("admin.dashboard"))
        except services.Invalid as e:
            error = str(e)
    return render_template("admin/goal.html", goal=current, error=error)


@bp.route("/audit")
@admin_only
def audit_log():
    rows = get_db().execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 200").fetchall()
    return render_template("admin/audit.html", rows=rows)


def safe_cell(value):
    """Stop spreadsheet programs treating typed text as a formula."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def csv_response(filename, header, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["One Family - DEMO DATA ONLY - not a financial statement"])
    writer.writerow(["Generated", services.local_time(services.now())])
    writer.writerow([])
    writer.writerow(header)
    writer.writerows([safe_cell(v) for v in row] for row in rows)
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@bp.route("/reports")
@admin_only
def reports():
    return render_template("admin/reports.html")


@bp.route("/reports/balances.csv")
@admin_only
def report_balances():
    members = services.members_with_balances()
    rows = [(m["full_name"], m["relationship"], "Active" if m["is_active"] else "Inactive",
             m["confirmed"], m["pending"]) for m in members]
    rows.append(("TOTAL", "", "", sum(m["confirmed"] for m in members),
                 sum(m["pending"] for m in members)))
    return csv_response(
        "one-family-demo-balances.csv",
        ["Member", "Relationship", "Account", "Confirmed savings (UGX)", "Pending, not counted (UGX)"],
        rows)


@bp.route("/reports/contributions.csv")
@admin_only
def report_contributions():
    try:
        found = services.find_contributions(**filters())
    except services.Invalid:
        abort(400)
    return csv_response(
        "one-family-demo-contributions.csv",
        ["Date", "Member", "Amount (UGX)", "Status", "Method", "Receipt reference", "Note", "Reason"],
        [(r["contribution_date"], r["full_name"], r["amount"], r["status"], r["method"],
          r["receipt_ref"], r["note"], r["status_reason"]) for r in found])
