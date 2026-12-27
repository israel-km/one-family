import secrets

from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for

from .. import services
from ..db import get_db, transaction
from ..security import login_required

bp = Blueprint("member", __name__)


@bp.route("/dashboard")
@login_required("member")
def dashboard():
    goal, _ = services.group_goal()
    return render_template(
        "dashboard.html",
        totals=services.member_totals(g.user["id"]),
        recent=services.find_contributions(member_id=g.user["id"], limit=5),
        goal=goal, suggested=services.SUGGESTED_MONTHLY)


@bp.route("/history")
@login_required("member")
def history():
    status = request.args.get("status", "")
    # The member id always comes from the session, never from the request.
    return render_template(
        "history.html", status=status,
        rows=services.find_contributions(member_id=g.user["id"], status=status),
        totals=services.member_totals(g.user["id"]))


def contribute_form(error=None, amount="", note=""):
    return render_template("contribute.html", error=error, amount=amount, note=note,
                           minimum=services.MIN_AMOUNT, maximum=services.MAX_AMOUNT)


@bp.route("/contribute", methods=["GET", "POST"])
@login_required("member")
def contribute():
    """Step 1: enter an amount. Step 2: review. Nothing is saved yet."""
    if request.method == "GET":
        return contribute_form()
    amount_text = request.form.get("amount", "")[:20]
    note = request.form.get("note", "")[:200]
    if request.form.get("edit"):
        return contribute_form(amount=amount_text, note=note)
    try:
        amount = services.parse_amount(amount_text)
        note = services.clean_text(note, "Note", maximum=100)
    except services.Invalid as e:
        return contribute_form(str(e), amount_text, note)
    session["pay_token"] = secrets.token_urlsafe(16)
    return render_template("review.html", amount=amount, note=note, token=session["pay_token"])


@bp.route("/contribute/confirm", methods=["POST"])
@login_required("member")
def confirm():
    token = request.form.get("token", "")
    conn = get_db()
    # A double tap or resubmission shows the first receipt instead of saving twice.
    existing = conn.execute(
        "SELECT receipt_ref FROM contributions WHERE request_token=? AND member_id=?",
        (token, g.user["id"])).fetchone()
    if existing:
        return redirect(url_for("member.receipt", ref=existing["receipt_ref"]))
    if not token or token != session.get("pay_token"):
        abort(400)
    try:
        amount = services.parse_amount(request.form.get("amount"))
        note = services.clean_text(request.form.get("note"), "Note", maximum=100)
    except services.Invalid as e:
        return contribute_form(str(e))
    with transaction() as conn:
        ref = services.add_contribution(
            conn, member_id=g.user["id"], amount=amount,
            on_date=services.today().isoformat(), method=services.DEMO_METHOD,
            status="pending", origin="member_demo", actor_id=g.user["id"],
            note=note, token=token)
        services.audit(conn, g.user, "Submitted demo contribution", ref,
                       services.format_ugx(amount))
    session.pop("pay_token", None)
    return redirect(url_for("member.receipt", ref=ref))


@bp.route("/receipt/<ref>")
@login_required()
def receipt(ref):
    row = get_db().execute(
        "SELECT c.*, u.full_name FROM contributions c JOIN users u ON u.id=c.member_id"
        " WHERE c.receipt_ref=?", (ref,)).fetchone()
    # Someone else's receipt looks exactly like a missing one.
    if not row or (g.user["role"] != "admin" and row["member_id"] != g.user["id"]):
        abort(404)
    return render_template("receipt.html", c=row)
