import os
import io
import uuid
from datetime import datetime, timezone
from flask import (
    Blueprint, render_template, request, redirect,
    url_for, flash, send_from_directory, current_app
)
from flask_login import login_required, current_user
from flask_wtf.csrf import generate_csrf
from werkzeug.utils import secure_filename

from dotenv import load_dotenv
load_dotenv()

import cloudinary
import cloudinary.uploader

from utils.resume_parser import (
    process_resume,
    match_resume_with_job,
    generate_improved_resume
)
from extensions import db
from models import Analysis

resume_bp = Blueprint("resume", __name__)

ALLOWED_EXTENSIONS = {"pdf", "docx"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB
UPLOAD_DIR = os.path.join(os.getcwd(), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Cloudinary Toggle (set USE_CLOUDINARY=true in .env on live server)
USE_CLOUDINARY = os.getenv("USE_CLOUDINARY", "false").lower() == "true"

if USE_CLOUDINARY:
    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET"),
        secure=True,
    )


def upload_to_cloudinary(local_path: str, filename: str) -> str:
    """Uploads PDF/DOCX as a public raw asset."""
    result = cloudinary.uploader.upload(
        local_path,
        resource_type="raw",
        type="upload",
        access_mode="public",
        public_id=f"resume_analyzer/{filename}",
        overwrite=True,
    )
    return result["secure_url"]


def delete_from_cloudinary(filename: str) -> None:
    """Deletes raw asset from Cloudinary when user deletes an entry."""
    if not USE_CLOUDINARY or not filename:
        return
    try:
        cloudinary.uploader.destroy(
            f"resume_analyzer/{filename}",
            resource_type="raw",
            type="upload",
            invalidate=True,
        )
    except Exception:
        current_app.logger.warning("Failed to delete Cloudinary asset: %s", filename)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def has_valid_file_signature(file_storage, ext: str) -> bool:
    """Verifies magic bytes so renamed executables/scripts are rejected."""
    pos = file_storage.tell()
    header = file_storage.read(8)
    file_storage.seek(pos)
    if ext == "pdf":
        return header.startswith(b"%PDF")
    if ext == "docx":
        return header.startswith(b"PK")
    return False


@resume_bp.route("/dashboard", methods=["GET", "POST"])
@login_required
def dashboard():
    if request.method == "POST":
        file = request.files.get("resume")
        job_description = request.form.get("jobDescription", "").strip()
        job_title = request.form.get("jobTitle", "").strip() or None

        if not file or file.filename == "":
            flash("No resume file uploaded.", "danger")
            return redirect(url_for("resume.dashboard"))

        if not allowed_file(file.filename):
            flash("Invalid file type. Please upload a PDF or DOCX file.", "danger")
            return redirect(url_for("resume.dashboard"))

        ext = file.filename.rsplit(".", 1)[1].lower()

        file.seek(0, io.SEEK_END)
        if file.tell() > MAX_FILE_SIZE:
            flash("File size exceeds the 5MB limit.", "danger")
            return redirect(url_for("resume.dashboard"))
        file.seek(0)

        if not has_valid_file_signature(file, ext):
            flash("Invalid or corrupted PDF/DOCX file.", "danger")
            return redirect(url_for("resume.dashboard"))

        if not job_description:
            flash("Job description is required.", "danger")
            return redirect(url_for("resume.dashboard"))

        # Cap job description length to prevent token abuse
        job_description = job_description[:5000]

        original_path = None
        improved_path = None

        try:
            # 1. Save original resume temporarily in uploads/ with unique name
            timestamp = int(datetime.now(timezone.utc).timestamp())
            unique_id = uuid.uuid4().hex[:8]
            original_filename = secure_filename(f"original_resume_{timestamp}_{unique_id}.{ext}")
            original_path = os.path.join(UPLOAD_DIR, original_filename)
            file.save(original_path)

            # 2. Extract text using pdfplumber / docx2txt
            resume_text = process_resume(original_path)
            if not resume_text or len(resume_text.strip()) < 30:
                flash(
                    "Could not extract readable text from this file. "
                    "Please upload a text-based PDF or DOCX (not a scanned image).",
                    "danger",
                )
                return redirect(url_for("resume.dashboard"))

            # 3. Run structured JSON analysis via Groq/Gemini
            analysis_result = match_resume_with_job(resume_text, job_description)
            if analysis_result.get("error") == "empty_resume":
                flash(analysis_result.get("feedback", "Empty resume."), "danger")
                return redirect(url_for("resume.dashboard"))

            match_percentage = analysis_result.get("match_percentage", 0)
            ats_score = analysis_result.get("ats_score", 0)
            keyword_match_score = analysis_result.get("keyword_match_score", 0)
            formatting_score = analysis_result.get("formatting_score", 0)

            strengths = analysis_result.get("strengths", [])
            matched_skills = analysis_result.get("matched_skills", [])
            missing_skills = analysis_result.get("missing_skills", [])
            improvements = analysis_result.get("improvements", [])
            summary_feedback = analysis_result.get("summary_feedback", "")
            feedback = analysis_result.get("feedback", "")

            # 4. Generate clean ATS-friendly .docx resume temporarily
            improved_filename = generate_improved_resume(resume_text, analysis_result)
            improved_path = os.path.join(UPLOAD_DIR, improved_filename) if improved_filename else None

            # 5. Upload to Cloudinary if enabled
            if USE_CLOUDINARY:
                original_stored_path = upload_to_cloudinary(original_path, original_filename)
                improved_stored_path = (
                    upload_to_cloudinary(improved_path, improved_filename)
                    if improved_path else None
                )
            else:
                original_stored_path = original_path
                improved_stored_path = improved_path

            resume_holder_name = analysis_result.get("Name", "N/A")
            resume_holder_email = analysis_result.get("email", "N/A")
            resume_holder_phone = analysis_result.get("phone", "N/A")

            # 6. Save structured entry to SQLite
            new_entry = Analysis(
                user_id=current_user.id,
                resume_holder_name=resume_holder_name,
                resume_holder_email=resume_holder_email,
                resume_holder_phone=resume_holder_phone,
                job_title=job_title,
                job_description=job_description,
                raw_resume_text=resume_text,
                match_percentage=match_percentage,
                ats_score=ats_score,
                keyword_match_score=keyword_match_score,
                formatting_score=formatting_score,
                strengths=strengths,
                matched_skills=matched_skills,
                missing_skills=missing_skills,
                improvements=improvements,
                summary_feedback=summary_feedback,
                original_filename=original_filename,
                original_file_path=original_stored_path,
                improved_filename=improved_filename,
                improved_file_path=improved_stored_path,
            )
            db.session.add(new_entry)
            db.session.commit()

            feedback_dict = {
                "Strengths": strengths,
                "Missing Skills": missing_skills,
                "Areas for Improvement": improvements,
            }

            flash("Resume uploaded and analyzed successfully!", "success")
            return render_template(
                "result.html",
                resume_text=resume_text,
                Name=resume_holder_name,
                email=resume_holder_email,
                phone=resume_holder_phone,
                match_percentage=match_percentage,
                ats_score=ats_score,
                keyword_match_score=keyword_match_score,
                formatting_score=formatting_score,
                summary_feedback=summary_feedback,
                feedback=feedback,
                feedback_dict=feedback_dict,
                matched_skills=matched_skills,
                missing_skills=missing_skills,
                download_filename=improved_filename,
                original_filename=original_filename,
            )

        except Exception:
            db.session.rollback()
            current_app.logger.exception("Error processing resume")
            flash("Something went wrong while processing your resume. Please try again.", "danger")
            return redirect(url_for("resume.dashboard"))

        finally:
            if USE_CLOUDINARY:
                for local_file in (original_path, improved_path):
                    if local_file and os.path.exists(local_file):
                        try:
                            os.remove(local_file)
                        except OSError:
                            pass

    return render_template(
        "dashboard.html",
        username=current_user.username,
        csrf_token=generate_csrf(),
    )


@resume_bp.route("/download/<filename>")
@login_required
def download_resume(filename):
    safe_name = secure_filename(filename)
    entry = Analysis.query.filter_by(
        improved_filename=safe_name,
        user_id=current_user.id
    ).first()
    if not entry:
        flash("File not found or access denied.", "danger")
        return redirect(url_for("resume.dashboard"))

    if entry.improved_file_path and entry.improved_file_path.startswith("http"):
        return redirect(entry.improved_file_path)

    return send_from_directory(UPLOAD_DIR, safe_name, as_attachment=True)


@resume_bp.route("/uploads/<filename>")
@login_required
def download_original_resume(filename):
    safe_name = secure_filename(filename)
    entry = Analysis.query.filter_by(
        original_filename=safe_name,
        user_id=current_user.id
    ).first()
    if not entry:
        flash("File not found or access denied.", "danger")
        return redirect(url_for("resume.dashboard"))

    if entry.original_file_path and entry.original_file_path.startswith("http"):
        return redirect(entry.original_file_path)

    return send_from_directory(UPLOAD_DIR, safe_name, as_attachment=True)


@resume_bp.route("/history")
@login_required
def history():
    analysis_data = (
        Analysis.query.filter_by(user_id=current_user.id)
        .order_by(Analysis.created_at.desc())
        .all()
    )

    analysis_entries = []
    for entry in analysis_data:
        analysis_entries.append({
            "id": str(entry.id),
            "holder_name": entry.resume_holder_name or current_user.username or "Anonymous",
            "holder_email": entry.resume_holder_email or "N/A",
            "holder_phone": entry.resume_holder_phone or "N/A",
            "match_percentage": entry.match_percentage or 0,
            "ats_score": entry.ats_score or 0,
            "keyword_match_score": entry.keyword_match_score or 0,
            "formatting_score": entry.formatting_score or 0,
            "job_description": entry.job_description or "N/A",
            "matched_skills": entry.matched_skills or [],
            "missing_skills": entry.missing_skills or [],
            "timestamp": entry.created_at or datetime.now(timezone.utc),
            "resume_url": url_for("resume.download_original_resume", filename=entry.original_filename or ""),
            "improved_resume_url": url_for("resume.download_resume", filename=entry.improved_filename or ""),
        })

    return render_template("history.html", analysis_entries=analysis_entries)


@resume_bp.route("/view-result/<int:entry_id>")
@login_required
def view_result(entry_id):
    entry = Analysis.query.filter_by(id=entry_id, user_id=current_user.id).first()
    if not entry:
        flash("Result not found or access denied.", "danger")
        return redirect(url_for("resume.history"))

    feedback_dict = {
        "Strengths": entry.strengths or [],
        "Missing Skills": entry.missing_skills or [],
        "Areas for Improvement": entry.improvements or [],
    }

    return render_template(
        "result.html",
        resume_text=entry.raw_resume_text or "",
        Name=entry.resume_holder_name or "N/A",
        email=entry.resume_holder_email or "N/A",
        phone=entry.resume_holder_phone or "N/A",
        match_percentage=entry.match_percentage or 0,
        ats_score=entry.ats_score or 0,
        keyword_match_score=entry.keyword_match_score or 0,
        formatting_score=entry.formatting_score or 0,
        summary_feedback=entry.summary_feedback or "",
        feedback=entry.summary_feedback or "",
        feedback_dict=feedback_dict,
        matched_skills=entry.matched_skills or [],
        missing_skills=entry.missing_skills or [],
        download_filename=entry.improved_filename,
        original_filename=entry.original_filename,
    )


@resume_bp.route("/delete-entry", methods=["POST"])
@login_required
def delete_entry():
    try:
        entry_id = int(request.form.get("entry_id", ""))
    except (ValueError, TypeError):
        flash("Invalid request.", "danger")
        return redirect(url_for("resume.history"))

    entry = Analysis.query.filter_by(id=entry_id, user_id=current_user.id).first()
    if not entry:
        flash("Entry not found.", "danger")
        return redirect(url_for("resume.history"))

    # Delete local files safely
    for path in (entry.original_file_path, entry.improved_file_path):
        if path and not path.startswith("http") and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    # Delete Cloudinary assets if stored remotely
    if entry.original_file_path and entry.original_file_path.startswith("http"):
        delete_from_cloudinary(entry.original_filename)
    if entry.improved_file_path and entry.improved_file_path.startswith("http"):
        delete_from_cloudinary(entry.improved_filename)

    db.session.delete(entry)
    db.session.commit()
    flash("Entry deleted successfully.", "success")
    return redirect(url_for("resume.history"))