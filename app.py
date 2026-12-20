import os
from flask import Flask, render_template
from dotenv import load_dotenv

from extensions import db, login_manager, csrf, init_db
from config import Config

# Load environment variables
load_dotenv()

# Initialize Flask App
app = Flask(__name__)
app.config.from_object(Config)

# Ensure persistent SECRET_KEY & proper HTTPS session cookies on Render
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", app.config.get("SECRET_KEY"))
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("RENDER") is not None
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Initialize Extensions & SQL Database
init_db(app)

# Import Models for Flask-Login
from models import User

# Register Blueprints
from routes.auth_routes import auth_bp
from routes.resume_routes import resume_bp

app.register_blueprint(auth_bp, url_prefix="/auth")
app.register_blueprint(resume_bp, url_prefix="/resume")


# Basic HTTP Security Headers
@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


# Home Route
@app.route("/")
def home():
    return render_template("intro.html")


# Run App (local dev only; Render uses gunicorn)
if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)