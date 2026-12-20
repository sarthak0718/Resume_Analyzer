import os
from dotenv import load_dotenv

# Load .env variables
load_dotenv()

class Config:
    # Render par Environment Variables mein SECRET_KEY zaroor set karna
    SECRET_KEY = os.getenv("SECRET_KEY") or os.urandom(24)
    WTF_CSRF_ENABLED = True

    # Secure session cookie settings
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("FLASK_ENV") == "production"

    # File upload limit (5 MB)
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024

    # SQL Database configuration (SQLite by default; override with DATABASE_URL in .env for PostgreSQL/MySQL)
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///resume_analyzer.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Brevo HTTP API configuration (replaces Flask-Mail SMTP for Render free tier)
    BREVO_API_KEY = os.getenv("BREVO_API_KEY")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER")

    # Cloudinary configuration
    USE_CLOUDINARY = os.getenv("USE_CLOUDINARY", "false").lower() == "true"
    CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME")
    CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY")
    CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET")

# AI Model configuration (Groq primary, Gemini fallback)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")