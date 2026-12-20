import os
from dotenv import load_dotenv
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_wtf import CSRFProtect
import cloudinary

# Load environment variables
load_dotenv()

# Initialize Flask extensions
db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()  # CSRF protection for forms

# Cloudinary setup using environment variables
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True,
)


@login_manager.user_loader
def load_user(user_id):
    from models import User  # Imported here to avoid circular import
    try:
        return db.session.get(User, int(user_id))
    except (ValueError, TypeError):
        return None


def init_db(app):
    # SQLite by default; override with DATABASE_URL in .env for PostgreSQL/MySQL
    db_uri = os.getenv("DATABASE_URL", "sqlite:///resume_analyzer.db")
    app.config["SQLALCHEMY_DATABASE_URI"] = db_uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # Init extensions
    db.init_app(app)

    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "info"

    csrf.init_app(app)

    # Create SQL tables automatically if they don't exist yet
    with app.app_context():
        import models  # Ensure models are registered before create_all()
        db.create_all()
        print("SQL database initialized successfully.")