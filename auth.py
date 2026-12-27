from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .. import security, services
from ..db import transaction

bp = Blueprint("auth", __name__)


def home_for(user):
    return url_for("admin.dashboard" if user["role"] == "admin" else "member.dashboard")


@bp.route("/")
def index():
    return redirect(home_for(g.user) if g.user else url_for("auth.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_for(g.user))
    error = None
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()[:30]
        password = request.form.get("password", "")[:128]
        user, error = security.verify_login(username, password, request.remote_addr or "")
        if user:
            security.start_session(user)
            return redirect(home_for(user))
    return render_template("login.html", error=error, username=username,
                           demo=current_app.config["DEMO_MODE"])


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have signed out.", "ok")
    return redirect(url_for("auth.login"))


@bp.route("/account/password", methods=["GET", "POST"])
@security.login_required()
def password():
    error = None
    if request.method == "POST":
        try:
            if services.is_protected(g.user["username"]):
                raise services.Invalid("Demo account passwords are locked on this shared demo.")
            if not check_password_hash(g.user["password_hash"], request.form.get("current", "")[:128]):
                raise services.Invalid("Your current password is not correct.")
            new = services.clean_password(request.form.get("new"), g.user["username"])
            if new != request.form.get("repeat"):
                raise services.Invalid("The two new passwords do not match.")
            if new == request.form.get("current"):
                raise services.Invalid("Choose a password different from the current one.")
            with transaction() as conn:
                conn.execute(
                    "UPDATE users SET password_hash=?, must_change_password=0,"
                    " session_version=session_version+1 WHERE id=?",
                    (security.hash_password(new), g.user["id"]))
                services.audit(conn, g.user, "Changed own password", g.user["username"])
            security.start_session(
                {"id": g.user["id"], "session_version": g.user["session_version"] + 1})
            flash("Your password has been changed.", "ok")
            return redirect(url_for("auth.index"))
        except services.Invalid as e:
            error = str(e)
    return render_template("password.html", error=error)
