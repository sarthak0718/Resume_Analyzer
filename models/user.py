from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_verified = db.Column(db.Boolean, default=False, nullable=False)

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    analyses = db.relationship(
        "Analysis",
        backref="user",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    @staticmethod
    def get_by_email(email: str):
        return User.query.filter_by(email=email.strip().lower()).first()

    @staticmethod
    def get_by_id(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (ValueError, TypeError):
            return None

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.email}>"


class Analysis(db.Model):
    __tablename__ = "analyses"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)

    # Extracted Candidate Details
    resume_holder_name = db.Column(db.String(150), nullable=True)
    resume_holder_email = db.Column(db.String(150), nullable=True)
    resume_holder_phone = db.Column(db.String(50), nullable=True)

    # Target Job Context
    job_title = db.Column(db.String(150), nullable=True)
    job_description = db.Column(db.Text, nullable=False)
    raw_resume_text = db.Column(db.Text, nullable=True)

    # Scoring Breakdown (0 - 100)
    match_percentage = db.Column(db.Integer, default=0, nullable=False)
    ats_score = db.Column(db.Integer, default=0, nullable=False)
    keyword_match_score = db.Column(db.Integer, default=0, nullable=False)
    formatting_score = db.Column(db.Integer, default=0, nullable=False)

    # Native JSON lists (no manual json.loads / json.dumps needed)
    strengths = db.Column(db.JSON, default=list)
    matched_skills = db.Column(db.JSON, default=list)
    missing_skills = db.Column(db.JSON, default=list)
    improvements = db.Column(db.JSON, default=list)

    # Summary & Metadata
    summary_feedback = db.Column(db.Text, nullable=True)
    improved_resume_content = db.Column(db.Text, nullable=True)
    model_used = db.Column(db.String(50), default="gemini-3.8-flash")

    # Local File Tracking (uploads/)
    original_filename = db.Column(db.String(255), nullable=True)
    original_file_path = db.Column(db.String(500), nullable=True)
    improved_filename = db.Column(db.String(255), nullable=True)
    improved_file_path = db.Column(db.String(500), nullable=True)

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<Analysis id={self.id} user_id={self.user_id} match={self.match_percentage}%>"