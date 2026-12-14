"""Authentication, first-run setup, and participant self-signup routes."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.extensions import db
from app.models import ROLE_ORGANIZER, ROLE_PARTICIPANT, User, utcnow_naive
from app.services.audit_service import get_setting, record_audit
from app.services.auth_service import create_user, seed_synthetic_workspace

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    needs_setup = User.query.count() == 0

    if request.method == "POST":
        action = request.form.get("action", "login")

        if action == "setup" and needs_setup:
            username = request.form.get("username", "").strip()
            email = request.form.get("email", "").strip()
            full_name = request.form.get("full_name", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")
            seed_demo = request.form.get("seed_demo") == "on"

            if password != confirm_password:
                flash("Passwords do not match.", "danger")
                return render_template("auth/login.html", needs_setup=True)

            try:
                organizer = create_user(
                    username=username,
                    email=email,
                    full_name=full_name,
                    password=password,
                    role=ROLE_ORGANIZER,
                    organization="EventSync Operations",
                )
                db.session.flush()
                record_audit(
                    action="SYSTEM_INITIALIZED",
                    target_type="user",
                    target_id=organizer.user_uid,
                    outcome="success",
                    reason="Initial Organizer account created via first-run setup.",
                    actor=organizer,
                )
                db.session.commit()

                if seed_demo:
                    seed_synthetic_workspace(organizer, password)
                    flash(
                        "Workspace initialized with synthetic demo data! Volunteer: 'checker.maya', Participant: 'alex.rivera' (using your chosen password).",
                        "success",
                    )
                else:
                    flash("Organizer workspace initialized. Welcome to EventSync!", "success")

                organizer.last_login_at = utcnow_naive()
                db.session.commit()
                login_user(organizer)
                return redirect(url_for("main.dashboard"))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "danger")
                return render_template("auth/login.html", needs_setup=True)

        identifier = request.form.get("identifier", "").strip().lower()
        password = request.form.get("password", "")
        remember = request.form.get("remember") == "on"

        user = User.query.filter(
            (User.username == identifier) | (User.email == identifier)
        ).first()

        if user is None or not user.check_password(password):
            record_audit(
                action="LOGIN_FAILED",
                target_type="user",
                target_id=identifier or "unknown",
                outcome="rejected",
                reason="Invalid username/email or password.",
                commit=True,
            )
            flash("Invalid credentials. Please check your username/email and password.", "danger")
            return render_template("auth/login.html", needs_setup=needs_setup), 401

        if not user.is_active:
            record_audit(
                action="LOGIN_BLOCKED_INACTIVE",
                target_type="user",
                target_id=user.user_uid,
                outcome="rejected",
                reason="Attempted login to deactivated user account.",
                actor=user,
                commit=True,
            )
            flash("This account has been deactivated by an Organizer.", "warning")
            return render_template("auth/login.html", needs_setup=needs_setup), 403

        user.last_login_at = utcnow_naive()
        record_audit(
            action="LOGIN_SUCCESS",
            target_type="user",
            target_id=user.user_uid,
            outcome="success",
            reason=f"Signed in as {user.role_label}.",
            actor=user,
        )
        db.session.commit()

        login_user(user, remember=remember)
        next_url = request.args.get("next", "")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("main.dashboard"))

    return render_template(
        "auth/login.html",
        needs_setup=needs_setup,
        allow_self_registration=get_setting("allow_self_registration", "true").lower() == "true",
    )


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if get_setting("allow_self_registration", "true").lower() != "true":
        flash("Self-registration is currently disabled by the Organizer.", "warning")
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        full_name = request.form.get("full_name", "").strip()
        organization = request.form.get("organization", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("auth/register.html"), 400

        try:
            user = create_user(
                username=username,
                email=email,
                full_name=full_name,
                password=password,
                role=ROLE_PARTICIPANT,
                organization=organization,
            )
            record_audit(
                action="USER_REGISTERED",
                target_type="user",
                target_id=user.user_uid,
                outcome="success",
                reason="Participant account registered.",
                actor=user,
            )
            db.session.commit()
            login_user(user)
            flash("Account created! You can now register for live workshop sessions.", "success")
            return redirect(url_for("main.dashboard"))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
            return render_template("auth/register.html"), 400

    return render_template("auth/register.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    record_audit(
        action="LOGOUT",
        target_type="user",
        target_id=current_user.user_uid,
        outcome="success",
        reason="User signed out.",
        actor=current_user,
        commit=True,
    )
    logout_user()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("auth.login"))
