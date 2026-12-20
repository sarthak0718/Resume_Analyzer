from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Regexp


class RegisterForm(FlaskForm):
    username = StringField("🧑 Username", validators=[
        DataRequired(message="Username is required"),
        Length(min=3, max=30, message="Username must be between 3 and 30 characters")
    ])
    email = StringField("📧 Email", validators=[
        DataRequired(message="Email is required"),
        Email(message="Invalid email address"),
        Length(max=120, message="Email is too long")
    ])
    password = PasswordField("🔐 Password", validators=[
        DataRequired(message="Password is required"),
        Length(min=8, max=128, message="Password must be between 8 and 128 characters")
    ])
    confirm_password = PasswordField("🔁 Confirm Password", validators=[
        DataRequired(message="Please confirm your password"),
        EqualTo("password", message="Passwords must match")
    ])
    submit = SubmitField("✅ Register")


class LoginForm(FlaskForm):
    email = StringField("📧 Email", validators=[
        DataRequired(message="Email is required"),
        Email(message="Invalid email address"),
        Length(max=120, message="Email is too long")
    ])
    password = PasswordField("🔐 Password", validators=[
        DataRequired(message="Password is required"),
        Length(max=128, message="Password is too long")
    ])
    submit = SubmitField("🔓 Login")


class OTPForm(FlaskForm):
    otp = StringField("🔑 Enter OTP", validators=[
        DataRequired(message="OTP is required"),
        Length(min=6, max=6, message="OTP must be exactly 6 digits"),
        Regexp(r"^\d{6}$", message="OTP must contain only numbers")
    ])
    submit = SubmitField("🔍 Verify")


class ForgotPasswordForm(FlaskForm):
    email = StringField("📧 Email", validators=[
        DataRequired(message="Email is required"),
        Email(message="Invalid email address"),
        Length(max=120, message="Email is too long")
    ])
    submit = SubmitField("📩 Send Reset OTP")


class ResetPasswordForm(FlaskForm):
    otp = StringField("🔑 Enter OTP", validators=[
        DataRequired(message="OTP is required"),
        Length(min=6, max=6, message="OTP must be exactly 6 digits"),
        Regexp(r"^\d{6}$", message="OTP must contain only numbers")
    ])
    new_password = PasswordField("🔐 New Password", validators=[
        DataRequired(message="New password is required"),
        Length(min=8, max=128, message="Password must be between 8 and 128 characters")
    ])
    confirm_password = PasswordField("🔁 Confirm New Password", validators=[
        DataRequired(message="Please confirm your password"),
        EqualTo("new_password", message="Passwords must match")
    ])
    submit = SubmitField("🔄 Reset Password")