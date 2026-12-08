"""
HR 1-Click Outreach & Resume Attachment Service.

Supports:
1. Direct SMTP / Gmail App Password delivery with real PDF or DOCX resume attachment.
2. Gmail Compose / mailto draft fallback when SMTP is not yet configured.
3. Pure-Python 1-page PDF resume generator fallback (compatible with PyFPDF & fpdf2)
   when an uploaded PDF is absent or Playwright Chromium is unavailable.
"""

import logging
import mimetypes
import re
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from fpdf import FPDF
from sqlalchemy.orm import Session

from backend.models.profile import UserProfile
from backend.models.resume import Resume
from backend.services.iim_resume_service import generate_iim_docx, generate_iim_pdf
from backend.services.ingestion.hr_finder import SECTOR_LABELS

logger = logging.getLogger(__name__)


def _latin1_safe(text: str) -> str:
    """Normalizes Unicode punctuation to ASCII/Latin-1 safe characters for core PDF fonts."""
    if not text:
        return ""
    replacements = {
        "\u2013": "-",
        "\u2014": "--",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
    }
    out = str(text)
    for src, dst in replacements.items():
        out = out.replace(src, dst)
    return out.encode("latin-1", errors="ignore").decode("latin-1")


def generate_clean_pdf_resume(profile_data: Dict[str, Any], active_resume: Optional[Resume] = None) -> bytes:
    """
    Generates a crisp 1-page PDF resume in pure Python (no Chromium required)
    using the candidate's verified profile and active resume data.
    """
    pdf = FPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()
    pdf.set_margins(14, 12, 14)

    name = _latin1_safe(profile_data.get("full_name") or "Candidate")
    headline = _latin1_safe(profile_data.get("headline") or profile_data.get("primary_role") or "Software & AI Engineer")
    email = _latin1_safe(profile_data.get("email") or "")
    phone = _latin1_safe(profile_data.get("phone") or "")
    location = _latin1_safe(profile_data.get("location") or "")
    links = [
        _latin1_safe(u)
        for u in (
            profile_data.get("linkedin_url"),
            profile_data.get("github_url"),
            profile_data.get("portfolio_url"),
        )
        if u
    ]

    # Header
    pdf.set_font("Times", "B", 17)
    pdf.cell(0, 7, name.upper(), ln=True, align="C")
    pdf.set_font("Times", "B", 10)
    pdf.set_text_color(45, 55, 72)
    pdf.cell(0, 5, headline, ln=True, align="C")

    contact_parts = [p for p in (phone, email, location, *links[:2]) if p]
    if contact_parts:
        pdf.set_font("Times", "", 8.5)
        pdf.set_text_color(71, 85, 105)
        pdf.multi_cell(0, 4.2, " | ".join(contact_parts), align="C")

    pdf.set_draw_color(30, 41, 59)
    pdf.line(14, pdf.get_y() + 1.5, 196, pdf.get_y() + 1.5)
    pdf.ln(3.5)

    def add_section(title: str):
        pdf.set_text_color(15, 23, 42)
        pdf.set_font("Times", "B", 10)
        pdf.cell(0, 5.5, _latin1_safe(title).upper(), ln=True)
        pdf.set_draw_color(148, 163, 184)
        pdf.line(14, pdf.get_y(), 196, pdf.get_y())
        pdf.ln(2)

    # Summary / Pitch
    pitch = _latin1_safe(profile_data.get("personal_pitch") or profile_data.get("bio") or "")
    if pitch:
        add_section("Profile Summary")
        pdf.set_font("Times", "", 9.2)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(0, 4.4, pitch[:600])
        pdf.ln(2)

    # Skills
    skills = [ _latin1_safe(s) for s in (profile_data.get("skills") or []) if s ]
    if not skills and active_resume and active_resume.parsed_json:
        skills = [ _latin1_safe(s) for s in (active_resume.parsed_json.get("skills") or []) if s ]
    if skills:
        add_section("Technical Skills")
        pdf.set_font("Times", "", 9.2)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(0, 4.4, ", ".join(skills[:24]))
        pdf.ln(2)

    # Experience
    experience = profile_data.get("experience") or []
    if experience:
        add_section("Experience")
        for exp in experience[:4]:
            comp = _latin1_safe(exp.get("company", ""))
            role = _latin1_safe(exp.get("role", ""))
            dates = _latin1_safe(f"{exp.get('start_date', '')} - {exp.get('end_date', 'Present')}")
            pdf.set_font("Times", "B", 9.5)
            pdf.set_text_color(15, 23, 42)
            pdf.cell(0, 4.8, f"{role} | {comp} ({dates})", ln=True)
            pdf.set_font("Times", "", 8.8)
            pdf.set_text_color(51, 65, 85)
            for b in (exp.get("bullets") or [])[:4]:
                if b and str(b).strip():
                    pdf.multi_cell(0, 4.1, f"* {_latin1_safe(str(b).strip())}")
            pdf.ln(1.2)

    # Projects
    projects = profile_data.get("projects") or []
    if projects:
        add_section("Key Projects")
        for proj in projects[:3]:
            title = _latin1_safe(proj.get("title", "Project"))
            tech = _latin1_safe(proj.get("tech", ""))
            header_line = f"{title} ({tech})" if tech else title
            pdf.set_font("Times", "B", 9.5)
            pdf.set_text_color(15, 23, 42)
            pdf.cell(0, 4.8, header_line, ln=True)
            pdf.set_font("Times", "", 8.8)
            pdf.set_text_color(51, 65, 85)
            for b in (proj.get("bullets") or [])[:3]:
                if b and str(b).strip():
                    pdf.multi_cell(0, 4.1, f"* {_latin1_safe(str(b).strip())}")
            pdf.ln(1.2)

    # Education
    education = profile_data.get("education") or []
    if education:
        add_section("Education")
        pdf.set_font("Times", "", 9.2)
        pdf.set_text_color(30, 41, 59)
        for edu in education[:3]:
            deg = _latin1_safe(edu.get("degree", ""))
            inst = _latin1_safe(edu.get("institution", ""))
            yr = _latin1_safe(edu.get("grad_year") or edu.get("year") or "")
            gpa = _latin1_safe(edu.get("gpa") or "")
            line = f"{deg} - {inst} ({yr})"
            if gpa:
                line += f" | {gpa}"
            pdf.cell(0, 4.6, line, ln=True)

    # Fallback raw text excerpt if profile had minimal structured fields
    if not experience and not projects and active_resume and active_resume.raw_text:
        add_section("Resume Highlights")
        pdf.set_font("Times", "", 8.8)
        pdf.set_text_color(51, 65, 85)
        pdf.multi_cell(0, 4.2, _latin1_safe(active_resume.raw_text[:2000]))

    raw_out = pdf.output(dest="S")
    if isinstance(raw_out, (bytes, bytearray)):
        return bytes(raw_out)
    return str(raw_out).encode("latin-1")


def _profile_to_dict(profile: Optional[UserProfile]) -> Dict[str, Any]:
    if not profile:
        return {}
    return {
        "id": profile.id,
        "full_name": profile.full_name,
        "email": profile.email,
        "phone": profile.phone,
        "location": profile.location,
        "headline": profile.headline,
        "bio": profile.bio,
        "github_url": profile.github_url,
        "linkedin_url": profile.linkedin_url,
        "portfolio_url": profile.portfolio_url,
        "primary_role": profile.primary_role,
        "personal_pitch": profile.personal_pitch,
        "proudest_project_highlight": profile.proudest_project_highlight,
        "skills": profile.skills or [],
        "experience": profile.experience or [],
        "projects": getattr(profile, "projects", None) or [],
        "education": profile.education or [],
    }


def resolve_candidate_resume_attachment(
    db: Session,
    user_id: str,
    resume_source: str = "auto",
    iim_theme: str = "classic",
) -> Tuple[str, bytes, str, str]:
    """
    Resolves the exact binary resume attachment for email dispatch.
    Returns (filename, file_bytes, mime_type, resolved_source_label).
    """
    profile = db.query(UserProfile).filter(UserProfile.id == user_id).first()
    profile_data = _profile_to_dict(profile)
    active_resume = (
        db.query(Resume)
        .filter(Resume.is_active == True)
        .order_by(Resume.created_at.desc())
        .first()
    )
    candidate_slug = re.sub(r"[^a-zA-Z0-9_]", "_", (profile_data.get("full_name") or user_id or "Candidate")).strip("_")

    # 1. Exact uploaded binary file (PDF / DOCX)
    if resume_source in ("auto", "uploaded") and active_resume and active_resume.file_data:
        mime = (
            active_resume.content_type
            or mimetypes.guess_type(active_resume.filename)[0]
            or "application/pdf"
        )
        return active_resume.filename, bytes(active_resume.file_data), mime, "uploaded"

    # 2. IIM DOCX requested
    if resume_source == "iim_docx":
        docx_filename = f"Resume_{candidate_slug}.docx"
        docx_path = Path(generate_iim_docx(profile_data, filename=docx_filename))
        if docx_path.exists():
            return (
                docx_filename,
                docx_path.read_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "iim_docx",
            )

    # 3. IIM PDF (Playwright if installed, pure-Python FPDF fallback otherwise)
    pdf_filename = f"Resume_{candidate_slug}.pdf"
    try:
        generated_path = Path(generate_iim_pdf(profile_data, filename=pdf_filename, theme=iim_theme or "classic"))
        if generated_path.exists() and generated_path.suffix.lower() == ".pdf":
            return pdf_filename, generated_path.read_bytes(), "application/pdf", "iim_pdf"
    except Exception as exc:
        logger.warning(f"Playwright IIM PDF fallback triggered: {exc}")

    pdf_bytes = generate_clean_pdf_resume(profile_data, active_resume=active_resume)
    return pdf_filename, pdf_bytes, "application/pdf", "generated_pdf"


def render_outreach_email(
    *,
    company: str,
    sector: str,
    hr_name: str,
    open_roles: List[str],
    profile: Optional[UserProfile],
    subject_template: str,
    body_template: str,
    resume_filename: str,
    role_override: Optional[str] = None,
    custom_subject: Optional[str] = None,
    custom_body: Optional[str] = None,
) -> Tuple[str, str]:
    """Renders smart, role-tailored email subject and body with verified candidate facts."""
    sector_label = SECTOR_LABELS.get(sector, "DeepTech & AI")
    default_role = (open_roles[0] if open_roles else f"{sector_label} Engineer")
    target_role = (role_override or default_role).strip()

    clean_hr = (hr_name or "").strip()
    if not clean_hr or clean_hr.lower() in ("talent acquisition team", "talent & recruiting team", "hiring founder / recruiter"):
        hr_greeting = f"Hello {company} Recruiting Team"
    else:
        first_word = clean_hr.split()[0]
        hr_greeting = f"Hello {first_word}"

    candidate_name = (profile.full_name if profile and profile.full_name else "Candidate").strip()
    skills_list = (profile.skills if profile and profile.skills else ["Python", "Machine Learning", "Systems Engineering"])
    skills_str = ", ".join(skills_list[:8])

    pitch = (
        (profile.personal_pitch if profile and profile.personal_pitch else "")
        or (profile.bio if profile and profile.bio else "")
        or f"I build production software and machine learning systems with a focus on {sector_label} applications."
    ).strip()

    links: List[str] = []
    if profile:
        if profile.linkedin_url:
            links.append(f"LinkedIn: {profile.linkedin_url}")
        if profile.github_url:
            links.append(f"GitHub: {profile.github_url}")
        if profile.portfolio_url:
            links.append(f"Portfolio: {profile.portfolio_url}")
    portfolio_links = "\n".join(links)

    contact_lines = []
    if profile and profile.email:
        contact_lines.append(profile.email)
    if profile and profile.phone:
        contact_lines.append(profile.phone)
    candidate_contact = " | ".join(contact_lines)

    replacements = {
        "{{hr_greeting}}": hr_greeting,
        "{{hr_name}}": clean_hr or "Recruiting Team",
        "{{company}}": company,
        "{{role}}": target_role,
        "{{sector_label}}": sector_label,
        "{{candidate_name}}": candidate_name,
        "{{candidate_contact}}": candidate_contact,
        "{{skills}}": skills_str,
        "{{portfolio_links}}": portfolio_links,
        "{{pitch}}": pitch,
        "{{resume_filename}}": resume_filename,
    }

    subj = custom_subject.strip() if custom_subject and custom_subject.strip() else subject_template
    body = custom_body.strip() if custom_body and custom_body.strip() else body_template

    for token, val in replacements.items():
        subj = subj.replace(token, val)
        body = body.replace(token, val)

    # Collapse extra blank lines if portfolio_links was empty
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return subj.strip(), body


def build_gmail_compose_url(to_email: str, subject: str, body: str) -> str:
    return (
        "https://mail.google.com/mail/?view=cm&fs=1"
        f"&to={quote(to_email)}"
        f"&su={quote(subject)}"
        f"&body={quote(body)}"
    )


def build_mailto_url(to_email: str, subject: str, body: str) -> str:
    return f"mailto:{quote(to_email)}?subject={quote(subject)}&body={quote(body)}"


def test_smtp_connection(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
) -> Dict[str, Any]:
    """Verifies SMTP login credentials cleanly without sending an email."""
    host = (smtp_host or "").strip()
    user = (smtp_user or "").strip()
    password = (smtp_password or "").strip()
    if not host or not user or not password:
        return {"success": False, "error": "SMTP host, email address, and App Password are required."}

    try:
        if int(smtp_port) == 465:
            with smtplib.SMTP_SSL(host, int(smtp_port), timeout=12) as server:
                server.login(user, password)
        else:
            with smtplib.SMTP(host, int(smtp_port), timeout=12) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(user, password)
        return {"success": True, "message": f"Authenticated cleanly with {host} as {user}."}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


def send_hr_email_with_resume(
    *,
    recipient_email: str,
    subject: str,
    body: str,
    resume_filename: str,
    resume_bytes: bytes,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    sender_name: str = "",
) -> Dict[str, Any]:
    """
    Dispatches an HR outreach email with the attached resume PDF/DOCX via SMTP.
    If SMTP credentials are missing, returns a Gmail Compose draft URL fallback.
    """
    host = (smtp_host or "").strip()
    user = (smtp_user or "").strip()
    password = (smtp_password or "").strip()

    if not host or not user or not password:
        return {
            "success": True,
            "delivery_method": "gmail_draft",
            "status": "drafted",
            "gmail_draft_url": build_gmail_compose_url(recipient_email, subject, body),
            "mailto_url": build_mailto_url(recipient_email, subject, body),
            "message": (
                "SMTP / Gmail App Password not configured yet. "
                "Prepared a pre-filled Gmail Draft link (configure Gmail App Password in HR Settings for automatic 1-click attachment sending)."
            ),
        }

    msg = MIMEMultipart()
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{user}>" if sender_name else user
    msg["To"] = recipient_email
    msg.attach(MIMEText(body, "plain", "utf-8"))

    part = MIMEApplication(resume_bytes, Name=resume_filename)
    part["Content-Disposition"] = f'attachment; filename="{resume_filename}"'
    msg.attach(part)

    try:
        if int(smtp_port) == 465:
            with smtplib.SMTP_SSL(host, int(smtp_port), timeout=15) as server:
                server.login(user, password)
                server.sendmail(user, recipient_email, msg.as_string())
        else:
            with smtplib.SMTP(host, int(smtp_port), timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(user, password)
                server.sendmail(user, recipient_email, msg.as_string())

        return {
            "success": True,
            "delivery_method": "smtp",
            "status": "sent",
            "message": f"Email with {resume_filename} sent directly to {recipient_email}!",
        }
    except Exception as exc:
        logger.error(f"SMTP outreach failed for {recipient_email}: {exc}")
        return {
            "success": False,
            "delivery_method": "smtp",
            "status": "failed",
            "error": str(exc),
            "gmail_draft_url": build_gmail_compose_url(recipient_email, subject, body),
        }
