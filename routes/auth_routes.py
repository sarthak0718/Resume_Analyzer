import os
import hmac
import secrets
import datetime
import requests
from flask import Blueprint, request, flash, redirect, url_for, render_template, session, current_app
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import login_user, logout_user, login_required
from extensions import db
from models import User
from forms import LoginForm, RegisterForm, OTPForm, ForgotPasswordForm, ResetPasswordForm

auth_bp = Blueprint('auth', __name__)

OTP_EXPIRY_MINUTES = 10
MAX_OTP_ATTEMPTS = 5
RESEND_COOLDOWN_SECONDS = 60


# 🔐 Helper: Cryptographically secure 6-digit OTP
def generate_otp() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


# 📧 Helper: Send OTP via Brevo HTTP API (works on Render free tier)
def send_otp_email(email: str, otp: str, purpose: str = "verify") -> bool:
    api_key = os.getenv("BREVO_API_KEY")
    sender_email = os.getenv("MAIL_DEFAULT_SENDER")

    if not api_key or not sender_email:
        current_app.logger.error("BREVO_API_KEY or MAIL_DEFAULT_SENDER is missing.")
        return False

    if purpose == "reset":
        subject = "Your OTP for Password Reset"
        body_intro = "Your OTP to reset your Resume Analyzer password is:"
    else:
        subject = "Your OTP for Email Verification"
        body_intro = "Your OTP for email verification is:"

    url = "https://api.brevo.com/v3/smtp/email"
    headers = {
        "api-key": api_key,
        "Content-Type": "application/json",
        "accept": "application/json",
    }
    payload = {
        "sender": {"name": "Resume Analyzer", "email": sender_email},
        "to": [{"email": email}],
        "subject": subject,
        "textContent": (
            f"Hello!\n\n"
            f"{body_intro} {otp}\n\n"
            f"It is valid for {OTP_EXPIRY_MINUTES} minutes. Do not share it with anyone.\n\n"
            f"Resume Analyzer"
        ),
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        if resp.status_code in (200, 201):
            return True
        current_app.logger.error("Brevo API error %s: %s", resp.status_code, resp.text)
        return False
    except requests.RequestException:
        current_app.logger.exception("Failed to reach Brevo email API.")
        return False


# 📝 Register Route
@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        username = form.username.data.strip()
        password_hash = generate_password_hash(form.password.data)

        if User.query.filter_by(email=email).first():
            flash("⚠️ Email already exists. Try logging in.", "warning")
            return redirect(url_for("auth.register"))

        otp = generate_otp()
        session["pending_user"] = {
            "username": username,
            "email": email,
            "password_hash": password_hash,
            "otp": otp,
            "otp_sent_time": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "attempts": 0,
        }

        if send_otp_email(email, otp, purpose="verify"):
            flash("✅ OTP sent to your email!", "success")
        else:
            flash("❌ Failed to send OTP email. Please try again later.", "danger")

        return redirect(url_for("auth.verify_otp"))

    return render_template("register.html", form=form)


# 🔁 Resend OTP
@auth_bp.route("/resend-otp", methods=["POST"])
def resend_otp():
    user = session.get("pending_user")
    if not user:
        flash("⚠️ Session expired. Please register again.", "danger")
        return redirect(url_for("auth.register"))

    now = datetime.datetime.now(datetime.timezone.utc)
    last_sent = datetime.datetime.fromisoformat(user["otp_sent_time"])

    if (now - last_sent).total_seconds() < RESEND_COOLDOWN_SECONDS:
        flash("⏳ Please wait before resending the OTP.", "warning")
        return redirect(url_for("auth.verify_otp"))

    new_otp = generate_otp()
    user["otp"] = new_otp
    user["otp_sent_time"] = now.isoformat()
    user["attempts"] = 0
    session["pending_user"] = user
    session.modified = True

    if send_otp_email(user["email"], new_otp, purpose="verify"):
        flash("📩 OTP resent to your email.", "success")
    else:
        flash("❌ Could not resend OTP. Please try again later.", "danger")

    return redirect(url_for("auth.verify_otp"))


# ✅ OTP Verification
@auth_bp.route('/verify-otp', methods=['GET', 'POST'])
def verify_otp():
    form = OTPForm()
    if form.validate_on_submit():
        entered_otp = form.otp.data.strip()
        user_data = session.get('pending_user')

        if not user_data:
            flash("⚠️ Session expired. Please register again.", "danger")
            return redirect(url_for("auth.register"))

        # Check OTP expiry (10 minutes)
        now = datetime.datetime.now(datetime.timezone.utc)
        sent_time = datetime.datetime.fromisoformat(user_data["otp_sent_time"])
        if (now - sent_time).total_seconds() > OTP_EXPIRY_MINUTES * 60:
            session.pop("pending_user", None)
            flash("⏳ OTP expired. Please register again.", "danger")
            return redirect(url_for("auth.register"))

        # Check max attempts
        attempts = user_data.get("attempts", 0)
        if attempts >= MAX_OTP_ATTEMPTS:
            session.pop("pending_user", None)
            flash("🚫 Too many invalid attempts. Please register again.", "danger")
            return redirect(url_for("auth.register"))

        if hmac.compare_digest(entered_otp, user_data["otp"]):
            # Re-check uniqueness before insert
            if User.query.filter_by(email=user_data["email"]).first():
                session.pop("pending_user", None)
                flash("⚠️ Email already registered. Please log in.", "warning")
                return redirect(url_for("auth.login"))

            new_user = User(
                username=user_data["username"],
                email=user_data["email"],
                password_hash=user_data["password_hash"],
                is_verified=True,
            )
            db.session.add(new_user)
            db.session.commit()

            session.pop("pending_user", None)
            flash("🎉 Registration complete! You can now log in.", "success")
            return redirect(url_for("auth.login"))
        else:
            user_data["attempts"] = attempts + 1
            session["pending_user"] = user_data
            session.modified = True
            remaining = MAX_OTP_ATTEMPTS - user_data["attempts"]
            flash(f"❌ Invalid OTP. {remaining} attempt(s) remaining.", "danger")

    return render_template("otp_verification.html", form=form)


# 🔐 Login Route
@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        password = form.password.data
        user = User.query.filter_by(email=email).first()

        if not user:
            flash("❌ Invalid email or password.", "danger")
        elif not user.is_verified:
            flash("⚠️ Account not verified. Please register again.", "warning")
        elif not check_password_hash(user.password_hash, password):
            flash("❌ Invalid email or password.", "danger")
        else:
            login_user(user)
            flash("✅ Login successful!", "success")
            return redirect(url_for("resume.dashboard"))

    return render_template("login.html", form=form)


# 🔑 Forgot Password Route
@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        now = datetime.datetime.now(datetime.timezone.utc)

        # Cooldown check (60 seconds)
        last_sent_iso = session.get("reset_last_sent")
        if last_sent_iso:
            last_sent = datetime.datetime.fromisoformat(last_sent_iso)
            elapsed = (now - last_sent).total_seconds()
            if elapsed < RESEND_COOLDOWN_SECONDS:
                wait = int(RESEND_COOLDOWN_SECONDS - elapsed)
                flash(f"⏳ Please wait {wait} seconds before requesting another OTP.", "warning")
                return redirect(url_for("auth.forgot_password"))

        session["reset_last_sent"] = now.isoformat()
        user = User.query.filter_by(email=email).first()

        # Always show generic message to prevent email enumeration
        if user:
            otp = generate_otp()
            session["password_reset"] = {
                "email": email,
                "otp_hash": generate_password_hash(otp),
                "otp_sent_time": now.isoformat(),
                "attempts": 0,
            }
            if not send_otp_email(email, otp, purpose="reset"):
                current_app.logger.error("Failed to send password reset OTP email.")
                flash("❌ Could not send reset email right now. Please try again later.", "danger")
                return redirect(url_for("auth.forgot_password"))

        flash("📩 If an account exists with this email, a 6-digit reset OTP has been sent.", "info")
        return redirect(url_for("auth.reset_password"))

    return render_template("forgot_password.html", form=form)


# 🔄 Reset Password Route
@auth_bp.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    reset_data = session.get("password_reset")
    if not reset_data:
        flash("⚠️ Please request a password reset OTP first.", "warning")
        return redirect(url_for("auth.forgot_password"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        now = datetime.datetime.now(datetime.timezone.utc)
        sent_time = datetime.datetime.fromisoformat(reset_data["otp_sent_time"])

        # Check OTP expiry (10 minutes)
        if (now - sent_time).total_seconds() > OTP_EXPIRY_MINUTES * 60:
            session.pop("password_reset", None)
            flash("⏳ OTP has expired. Please request a new one.", "danger")
            return redirect(url_for("auth.forgot_password"))

        # Check max attempts (anti brute-force)
        attempts = reset_data.get("attempts", 0)
        if attempts >= MAX_OTP_ATTEMPTS:
            session.pop("password_reset", None)
            flash("🚫 Too many invalid attempts. Please request a new OTP.", "danger")
            return redirect(url_for("auth.forgot_password"))

        entered_otp = form.otp.data.strip()
        if not check_password_hash(reset_data["otp_hash"], entered_otp):
            reset_data["attempts"] = attempts + 1
            session["password_reset"] = reset_data
            session.modified = True
            remaining = MAX_OTP_ATTEMPTS - reset_data["attempts"]
            flash(f"❌ Invalid OTP. {remaining} attempt(s) remaining.", "danger")
            return redirect(url_for("auth.reset_password"))

        user = User.query.filter_by(email=reset_data["email"]).first()
        if not user:
            session.pop("password_reset", None)
            flash("❌ Something went wrong. Please try again.", "danger")
            return redirect(url_for("auth.forgot_password"))

        user.password_hash = generate_password_hash(form.new_password.data)
        user.is_verified = True
        db.session.commit()

        # Clear all reset session state immediately
        session.pop("password_reset", None)
        session.pop("reset_last_sent", None)

        flash("✅ Password reset successful! You can now log in with your new password.", "success")
        return redirect(url_for("auth.login"))
import os
import hmac
import secrets
import datetime
import requests
from flask import Blueprint, request, flash, redirect, url_for, render_template, session, current_app
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import login_user, logout_user, login_required
from extensions import db
from models import User
from forms import LoginForm, RegisterForm, OTPForm, ForgotPasswordForm, ResetPasswordForm

auth_bp = Blueprint('auth', __name__)

OTP_EXPIRY_MINUTES = 10
MAX_OTP_ATTEMPTS = 5
RESEND_COOLDOWN_SECONDS = 60


# 🔐 Helper: Cryptographically secure 6-digit OTP
def generate_otp() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


# 📧 Helper: Send OTP via Brevo HTTP API (works on Render free tier)
def send_otp_email(email: str, otp: str, purpose: str = "verify") -> bool:
    api_key = os.getenv("BREVO_API_KEY")
    sender_email = os.getenv("MAIL_DEFAULT_SENDER")

    if not api_key or not sender_email:
        current_app.logger.error("BREVO_API_KEY or MAIL_DEFAULT_SENDER is missing.")
        return False

    if purpose == "reset":
        subject = "Your OTP for Password Reset"
        body_intro = "Your OTP to reset your Resume Analyzer password is:"
    else:
        subject = "Your OTP for Email Verification"
        body_intro = "Your OTP for email verification is:"

    url = "https://api.brevo.com/v3/smtp/email"
    headers = {
        "api-key": api_key,
        "Content-Type": "application/json",
        "accept": "application/json",
    }
    payload = {
        "sender": {"name": "Resume Analyzer", "email": sender_email},
        "to": [{"email": email}],
        "subject": subject,
        "textContent": (
            f"Hello!\n\n"
            f"{body_intro} {otp}\n\n"
            f"It is valid for {OTP_EXPIRY_MINUTES} minutes. Do not share it with anyone.\n\n"
            f"Resume Analyzer"
        ),
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        if resp.status_code in (200, 201):
            return True
        current_app.logger.error("Brevo API error %s: %s", resp.status_code, resp.text)
        return False
    except requests.RequestException:
        current_app.logger.exception("Failed to reach Brevo email API.")
        return False


# 📝 Register Route
@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        username = form.username.data.strip()
        password_hash = generate_password_hash(form.password.data)

        if User.query.filter_by(email=email).first():
            flash("⚠️ Email already exists. Try logging in.", "warning")
            return redirect(url_for("auth.register"))

        otp = generate_otp()
        session["pending_user"] = {
            "username": username,
            "email": email,
            "password_hash": password_hash,
            "otp": otp,
            "otp_sent_time": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "attempts": 0,
        }
        session.modified = True

        if send_otp_email(email, otp, purpose="verify"):
            flash("✅ OTP sent to your email!", "success")
        else:
            flash("❌ Failed to send OTP email. Please try again later.", "danger")

        return redirect(url_for("auth.verify_otp"))

    return render_template("register.html", form=form)


# 🔁 Resend OTP
@auth_bp.route("/resend-otp", methods=["POST"])
def resend_otp():
    user = session.get("pending_user")
    if not user:
        flash("⚠️ Session expired. Please register again.", "danger")
        return redirect(url_for("auth.register"))

    now = datetime.datetime.now(datetime.timezone.utc)
    last_sent = datetime.datetime.fromisoformat(user["otp_sent_time"])

    if (now - last_sent).total_seconds() < RESEND_COOLDOWN_SECONDS:
        flash("⏳ Please wait before resending the OTP.", "warning")
        return redirect(url_for("auth.verify_otp"))

    new_otp = generate_otp()
    user["otp"] = new_otp
    user["otp_sent_time"] = now.isoformat()
    user["attempts"] = 0
    session["pending_user"] = user
    session.modified = True

    if send_otp_email(user["email"], new_otp, purpose="verify"):
        flash("📩 OTP resent to your email.", "success")
    else:
        flash("❌ Could not resend OTP. Please try again later.", "danger")

    return redirect(url_for("auth.verify_otp"))


# ✅ OTP Verification
@auth_bp.route('/verify-otp', methods=['GET', 'POST'])
def verify_otp():
    form = OTPForm()
    if form.validate_on_submit():
        entered_otp = form.otp.data.strip()
        user_data = session.get('pending_user')

        if not user_data:
            flash("⚠️ Session expired. Please register again.", "danger")
            return redirect(url_for("auth.register"))

        # Check OTP expiry (10 minutes)
        now = datetime.datetime.now(datetime.timezone.utc)
        sent_time = datetime.datetime.fromisoformat(user_data["otp_sent_time"])
        if (now - sent_time).total_seconds() > OTP_EXPIRY_MINUTES * 60:
            session.pop("pending_user", None)
            flash("⏳ OTP expired. Please register again.", "danger")
            return redirect(url_for("auth.register"))

        # Check max attempts
        attempts = user_data.get("attempts", 0)
        if attempts >= MAX_OTP_ATTEMPTS:
            session.pop("pending_user", None)
            flash("🚫 Too many invalid attempts. Please register again.", "danger")
            return redirect(url_for("auth.register"))

        if hmac.compare_digest(entered_otp, user_data["otp"]):
            # Re-check uniqueness before insert
            if User.query.filter_by(email=user_data["email"]).first():
                session.pop("pending_user", None)
                flash("⚠️ Email already registered. Please log in.", "warning")
                return redirect(url_for("auth.login"))

            new_user = User(
                username=user_data["username"],
                email=user_data["email"],
                password_hash=user_data["password_hash"],
                is_verified=True,
            )
            db.session.add(new_user)
            db.session.commit()

            session.pop("pending_user", None)
            flash("🎉 Registration complete! You can now log in.", "success")
            return redirect(url_for("auth.login"))
        else:
            user_data["attempts"] = attempts + 1
            session["pending_user"] = user_data
            session.modified = True
            remaining = MAX_OTP_ATTEMPTS - user_data["attempts"]
            flash(f"❌ Invalid OTP. {remaining} attempt(s) remaining.", "danger")

    return render_template("otp_verification.html", form=form)


# 🔐 Login Route
@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        password = form.password.data
        user = User.query.filter_by(email=email).first()

        if not user:
            flash("❌ Invalid email or password.", "danger")
        elif not user.is_verified:
            flash("⚠️ Account not verified. Please register again.", "warning")
        elif not check_password_hash(user.password_hash, password):
            flash("❌ Invalid email or password.", "danger")
        else:
            login_user(user)
            flash("✅ Login successful!", "success")
            return redirect(url_for("resume.dashboard"))

    return render_template("login.html", form=form)


# 🔑 Forgot Password Route
@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        now = datetime.datetime.now(datetime.timezone.utc)

        # Cooldown check (60 seconds)
        last_sent_iso = session.get("reset_last_sent")
        if last_sent_iso:
            last_sent = datetime.datetime.fromisoformat(last_sent_iso)
            elapsed = (now - last_sent).total_seconds()
            if elapsed < RESEND_COOLDOWN_SECONDS:
                wait = int(RESEND_COOLDOWN_SECONDS - elapsed)
                flash(f"⏳ Please wait {wait} seconds before requesting another OTP.", "warning")
                return redirect(url_for("auth.forgot_password"))

        session["reset_last_sent"] = now.isoformat()
        user = User.query.filter_by(email=email).first()

        # Always show generic message to prevent email enumeration
        if user:
            otp = generate_otp()
            session["password_reset"] = {
                "email": email,
                "otp_hash": generate_password_hash(otp),
                "otp_sent_time": now.isoformat(),
                "attempts": 0,
            }
            session.modified = True
            if not send_otp_email(email, otp, purpose="reset"):
                current_app.logger.error("Failed to send password reset OTP email.")
                flash("❌ Could not send reset email right now. Please try again later.", "danger")
                return redirect(url_for("auth.forgot_password"))
        else:
            # Dummy reset state so unregistered emails don't trigger a redirect loop
            session["password_reset"] = {
                "email": email,
                "otp_hash": generate_password_hash(generate_otp()),
                "otp_sent_time": now.isoformat(),
                "attempts": 0,
            }
            session.modified = True

        flash("📩 If an account exists with this email, a 6-digit reset OTP has been sent.", "info")
        return redirect(url_for("auth.reset_password"))

    return render_template("forgot_password.html", form=form)


# 🔄 Reset Password Route
@auth_bp.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    reset_data = session.get("password_reset")
    if not reset_data:
        flash("⚠️ Please request a password reset OTP first.", "warning")
        return redirect(url_for("auth.forgot_password"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        now = datetime.datetime.now(datetime.timezone.utc)
        sent_time = datetime.datetime.fromisoformat(reset_data["otp_sent_time"])

        # Check OTP expiry (10 minutes)
        if (now - sent_time).total_seconds() > OTP_EXPIRY_MINUTES * 60:
            session.pop("password_reset", None)
            flash("⏳ OTP has expired. Please request a new one.", "danger")
            return redirect(url_for("auth.forgot_password"))

        # Check max attempts (anti brute-force)
        attempts = reset_data.get("attempts", 0)
        if attempts >= MAX_OTP_ATTEMPTS:
            session.pop("password_reset", None)
            flash("🚫 Too many invalid attempts. Please request a new OTP.", "danger")
            return redirect(url_for("auth.forgot_password"))

        entered_otp = form.otp.data.strip()
        if not check_password_hash(reset_data["otp_hash"], entered_otp):
            reset_data["attempts"] = attempts + 1
            session["password_reset"] = reset_data
            session.modified = True
            remaining = MAX_OTP_ATTEMPTS - reset_data["attempts"]
            flash(f"❌ Invalid OTP. {remaining} attempt(s) remaining.", "danger")
            return redirect(url_for("auth.reset_password"))

        user = User.query.filter_by(email=reset_data["email"]).first()
        if not user:
            session.pop("password_reset", None)
            flash("❌ Something went wrong. Please try again.", "danger")
            return redirect(url_for("auth.forgot_password"))

        user.password_hash = generate_password_hash(form.new_password.data)
        user.is_verified = True
        db.session.commit()

        # Clear all reset session state immediately
        session.pop("password_reset", None)
        session.pop("reset_last_sent", None)

        flash("✅ Password reset successful! You can now log in with your new password.", "success")
        return redirect(url_for("auth.login"))

    return render_template("reset_password.html", form=form)


# 🚪 Logout Route
@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    flash("👋 Logged out successfully.", "info")
    return redirect(url_for('auth.login'))
    return render_template("reset_password.html", form=form)


# 🚪 Logout Route
@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    flash("👋 Logged out successfully.", "info")
    return redirect(url_for('auth.login'))