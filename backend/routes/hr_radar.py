"""
FastAPI routes for HR Radar & 1-Click Resume Outreach.
Supports AI, Data Science, Robotics, Drones, and Aviation live HR discovery
and 1-click email dispatch with attached PDF/DOCX resume.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import get_db
from backend.models.hr_contact import HRContact, HROutreachLog, HRSettings
from backend.models.job import Job
from backend.models.profile import UserProfile
from backend.models.resume import Resume
from backend.routes.profile import resolve_target_user_id
from backend.services.hr_outreach import (
    build_gmail_compose_url,
    build_mailto_url,
    render_outreach_email,
    resolve_candidate_resume_attachment,
    send_hr_email_with_resume,
    test_smtp_connection,
)
from backend.services.ingestion.hr_finder import (
    DEEPTECH_COMPANY_TARGETS,
    SECTOR_KEYWORDS,
    SECTOR_LABELS,
    classify_sector,
    discover_domain_emails,
    extract_emails_from_html,
    normalize_domain,
    run_hybrid_hr_discovery,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/hr", tags=["HR Radar & Outreach"])

ALLOWED_SECTORS = ("all", "ai", "datascience", "robotics", "drones", "aviation")


class DiscoverHRRequest(BaseModel):
    sectors: Optional[List[str]] = None
    live_crawl_limit: int = Field(default=10, ge=1, le=25)


class DomainLookupRequest(BaseModel):
    domain: str
    company_name: Optional[str] = None
    sector: Optional[str] = None


class ManualHRContactRequest(BaseModel):
    company: str
    email: str
    hr_name: Optional[str] = "Talent Acquisition Team"
    hr_role: Optional[str] = "HR & Recruiting"
    sector: str = "ai"
    location: Optional[str] = "Global / Remote"
    open_roles: Optional[List[str]] = None
    careers_url: Optional[str] = ""


class HRSettingsUpdateRequest(BaseModel):
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = Field(default=None, ge=1, le=65535)
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    clear_smtp_password: Optional[bool] = False
    sender_name: Optional[str] = None
    hunter_api_key: Optional[str] = None
    clear_hunter_api_key: Optional[bool] = False
    apollo_api_key: Optional[str] = None
    clear_apollo_api_key: Optional[bool] = False
    default_resume_source: Optional[str] = None
    default_iim_theme: Optional[str] = None
    email_subject_template: Optional[str] = None
    email_body_template: Optional[str] = None
    preview_before_send: Optional[bool] = None


class TestSMTPRequest(BaseModel):
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None


class EmailPreviewRequest(BaseModel):
    contact_id: str
    role_override: Optional[str] = None
    resume_source: Optional[str] = None
    iim_theme: Optional[str] = None


class SendHREmailRequest(BaseModel):
    contact_id: str
    role_override: Optional[str] = None
    custom_subject: Optional[str] = None
    custom_body: Optional[str] = None
    resume_source: Optional[str] = None
    iim_theme: Optional[str] = None


def _mask_secret(value: str) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    if len(clean) <= 4:
        return "***"
    return f"***{clean[-4:]}"


def get_or_create_hr_settings(db: Session, user_id: str) -> HRSettings:
    rec = db.query(HRSettings).filter(HRSettings.user_id == user_id).first()
    if not rec:
        profile = db.query(UserProfile).filter(UserProfile.id == user_id).first()
        rec = HRSettings(
            user_id=user_id,
            smtp_host=settings.SMTP_HOST or "smtp.gmail.com",
            smtp_port=settings.SMTP_PORT or 587,
            smtp_user=settings.SMTP_USER or "",
            smtp_password=settings.SMTP_PASSWORD or "",
            sender_name=(profile.full_name if profile and profile.full_name else user_id),
            hunter_api_key=settings.HUNTER_API_KEY or "",
            apollo_api_key=settings.APOLLO_API_KEY or "",
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
    return rec


def _serialize_settings(rec: HRSettings) -> Dict[str, Any]:
    return {
        "user_id": rec.user_id,
        "smtp_host": rec.smtp_host or "smtp.gmail.com",
        "smtp_port": rec.smtp_port or 587,
        "smtp_user": rec.smtp_user or "",
        "smtp_configured": bool((rec.smtp_host or "").strip() and (rec.smtp_user or "").strip() and (rec.smtp_password or "").strip()),
        "smtp_password_preview": _mask_secret(rec.smtp_password or ""),
        "sender_name": rec.sender_name or "",
        "hunter_configured": bool((rec.hunter_api_key or "").strip()),
        "hunter_key_preview": _mask_secret(rec.hunter_api_key or ""),
        "apollo_configured": bool((rec.apollo_api_key or "").strip()),
        "apollo_key_preview": _mask_secret(rec.apollo_api_key or ""),
        "default_resume_source": rec.default_resume_source or "auto",
        "default_iim_theme": rec.default_iim_theme or "classic",
        "email_subject_template": rec.email_subject_template,
        "email_body_template": rec.email_body_template,
        "preview_before_send": bool(rec.preview_before_send),
    }


def _upsert_hr_contacts(db: Session, items: List[Dict[str, Any]]) -> Dict[str, int]:
    existing = db.query(HRContact).all()
    by_email = {c.email.lower(): c for c in existing if c.email}

    newly_added = 0
    updated = 0
    now = datetime.now(timezone.utc)

    for item in items:
        email = (item.get("email") or "").strip().lower()
        if not email or "@" not in email:
            continue
        dom = normalize_domain(item.get("domain") or email)
        sec = (item.get("sector") or "ai").lower()
        if sec not in SECTOR_LABELS:
            sec = "ai"

        matched = by_email.get(email)
        if matched:
            # Upgrade metadata if a higher-confidence or named source arrived
            if item.get("hr_name") and matched.hr_name in ("Talent Acquisition Team", "Talent & Recruiting Team", "HR & Careers Desk"):
                matched.hr_name = item["hr_name"]
            if item.get("hr_role") and item.get("source") in ("Hunter.io", "Apollo.io", "HN Hiring Live"):
                matched.hr_role = item["hr_role"]
                matched.source = item["source"]
            if item.get("verification_status") in ("live_scraped", "api_verified"):
                matched.verification_status = item["verification_status"]
            if int(item.get("confidence_score") or 0) > (matched.confidence_score or 0):
                matched.confidence_score = int(item["confidence_score"])
            if item.get("open_roles"):
                existing_roles = list(matched.open_roles or [])
                for r in item["open_roles"]:
                    if r and r not in existing_roles:
                        existing_roles.append(r)
                matched.open_roles = existing_roles[:8]
            matched.last_verified_at = now
            updated += 1
        else:
            new_contact = HRContact(
                id=f"hr_{uuid.uuid4().hex[:12]}",
                company=(item.get("company") or dom.split(".")[0].title()).strip(),
                domain=dom,
                hr_name=(item.get("hr_name") or "Talent & Recruiting Team").strip(),
                hr_role=(item.get("hr_role") or "HR & Recruiting").strip(),
                email=email,
                sector=sec,
                company_type=(item.get("company_type") or "Startup").strip(),
                location=(item.get("location") or "Global / Remote").strip(),
                open_roles=list(item.get("open_roles") or []),
                careers_url=(item.get("careers_url") or f"https://{dom}/careers").strip(),
                source=(item.get("source") or "Live Career Page").strip(),
                verification_status=(item.get("verification_status") or "mx_verified").strip(),
                confidence_score=int(item.get("confidence_score") or 80),
                notes=(item.get("notes") or "").strip(),
                last_verified_at=now,
            )
            db.add(new_contact)
            by_email[email] = new_contact
            newly_added += 1

    db.commit()
    return {"newly_added": newly_added, "updated": updated}


def _seed_baseline_deeptech_contacts(db: Session) -> int:
    """Fast baseline seed from target DeepTech directory + any emails found inside existing DB jobs."""
    seed_items: List[Dict[str, Any]] = []
    for target in DEEPTECH_COMPANY_TARGETS:
        for inbox in target.get("known_inboxes", []):
            seed_items.append({
                "company": target["company"],
                "domain": target["domain"],
                "hr_name": "Talent & Recruiting Team",
                "hr_role": "HR & Careers Desk",
                "email": inbox,
                "sector": target["sector"],
                "company_type": target["company_type"],
                "location": target["location"],
                "open_roles": target["open_roles"],
                "careers_url": target["careers_url"],
                "source": "Verified Career Page",
                "verification_status": "mx_verified",
                "confidence_score": 82,
                "notes": f"Recruiting contact for {target['company']} ({SECTOR_LABELS[target['sector']]})",
            })

    # Also harvest any real recruiting emails present inside ingested job descriptions
    jobs = db.query(Job).filter(Job.is_active == True).limit(200).all()
    for j in jobs:
        text = f"{j.title or ''} {j.description or ''}"
        lowered = text.lower()
        if not any(
            kw in lowered
            for sec in SECTOR_KEYWORDS.values()
            for kw in sec
        ):
            continue
        emails = extract_emails_from_html(j.description or "")
        if not emails:
            continue
        sec = classify_sector(text, default_sector="ai")
        seed_items.append({
            "company": j.company,
            "domain": normalize_domain(emails[0]),
            "hr_name": "Hiring Team",
            "hr_role": f"Recruiter ({j.primary_source})",
            "email": emails[0],
            "sector": sec,
            "company_type": "Startup",
            "location": j.location or "Remote",
            "open_roles": [j.title],
            "careers_url": (j.apply_urls[0] if j.apply_urls else ""),
            "source": f"Job Feed ({j.primary_source})",
            "verification_status": "live_scraped",
            "confidence_score": 88,
            "notes": f"Extracted from active {j.title} listing",
        })

    stats = _upsert_hr_contacts(db, seed_items)
    return stats["newly_added"]


@router.get("/contacts")
def list_hr_contacts(
    sector: str = Query("all", description="all, ai, datascience, robotics, drones, aviation"),
    search: Optional[str] = Query(None),
    auto_seed: bool = Query(True),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    normalized_sector = (sector or "all").strip().lower()
    if normalized_sector not in ALLOWED_SECTORS:
        raise HTTPException(status_code=400, detail=f"Invalid sector. Choose from: {', '.join(ALLOWED_SECTORS)}")

    total_in_db = db.query(HRContact).count()
    if total_in_db == 0 and auto_seed:
        _seed_baseline_deeptech_contacts(db)

    all_contacts = db.query(HRContact).order_by(desc(HRContact.confidence_score), desc(HRContact.last_verified_at)).all()

    sector_counts: Dict[str, int] = {sec: 0 for sec in ALLOWED_SECTORS}
    sector_counts["all"] = len(all_contacts)
    for c in all_contacts:
        sec_key = (c.sector or "ai").lower()
        if sec_key in sector_counts:
            sector_counts[sec_key] += 1

    # Load user's outreach status map
    logs = (
        db.query(HROutreachLog)
        .filter(HROutreachLog.user_id == target_user)
        .order_by(desc(HROutreachLog.sent_at))
        .all()
    )
    outreach_by_email: Dict[str, HROutreachLog] = {}
    for lg in logs:
        key = (lg.recipient_email or "").lower()
        if key and key not in outreach_by_email:
            outreach_by_email[key] = lg

    filtered = []
    search_lower = (search or "").strip().lower()
    for c in all_contacts:
        if normalized_sector != "all" and (c.sector or "").lower() != normalized_sector:
            continue
        if search_lower:
            haystack = " ".join([
                c.company or "",
                c.domain or "",
                c.hr_name or "",
                c.email or "",
                c.location or "",
                " ".join(c.open_roles or []),
            ]).lower()
            if search_lower not in haystack:
                continue
        item = c.to_dict()
        item["sector_label"] = SECTOR_LABELS.get(c.sector, "DeepTech")
        log_rec = outreach_by_email.get((c.email or "").lower())
        item["outreach"] = (
            {
                "status": log_rec.status,
                "delivery_method": log_rec.delivery_method,
                "sent_at": log_rec.sent_at.isoformat() if log_rec.sent_at else None,
                "resume_filename": log_rec.resume_filename,
            }
            if log_rec
            else None
        )
        filtered.append(item)

    hr_cfg = get_or_create_hr_settings(db, target_user)
    active_resume = (
        db.query(Resume)
        .filter(Resume.is_active == True)
        .order_by(Resume.created_at.desc())
        .first()
    )

    return {
        "count": len(filtered),
        "sector_counts": sector_counts,
        "contacts": filtered,
        "settings": _serialize_settings(hr_cfg),
        "active_resume": {
            "id": active_resume.id if active_resume else None,
            "filename": active_resume.filename if active_resume else None,
            "has_binary": bool(active_resume and active_resume.file_data),
        },
    }


@router.post("/discover")
async def discover_live_hr_contacts(
    payload: DiscoverHRRequest = DiscoverHRRequest(),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    """Triggers a live hybrid HR scan (career pages + HN Who Is Hiring + MX + optional Hunter/Apollo)."""
    target_user = resolve_target_user_id(user_id, x_user_id)
    hr_cfg = get_or_create_hr_settings(db, target_user)

    target_sectors = [
        s.lower() for s in (payload.sectors or list(SECTOR_LABELS.keys()))
        if s.lower() in SECTOR_LABELS
    ] or list(SECTOR_LABELS.keys())

    result = await run_hybrid_hr_discovery(
        sectors=target_sectors,
        hunter_api_key=hr_cfg.hunter_api_key or "",
        apollo_api_key=hr_cfg.apollo_api_key or "",
        live_crawl_limit=payload.live_crawl_limit,
    )

    db_stats = _upsert_hr_contacts(db, result["contacts"])

    # Also harvest any matching emails from active DB jobs
    job_stats_added = _seed_baseline_deeptech_contacts(db) if db.query(HRContact).count() == 0 else 0

    return {
        "success": True,
        "newly_added": db_stats["newly_added"] + job_stats_added,
        "updated": db_stats["updated"],
        "total_discovered": len(result["contacts"]),
        "scan_stats": result["stats"],
        "scanned_at": result["scanned_at"],
    }


@router.post("/lookup-domain")
async def lookup_company_domain(
    payload: DomainLookupRequest,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    """Runs live career-page crawling, MX verification, and optional Hunter/Apollo lookup for any domain."""
    target_user = resolve_target_user_id(user_id, x_user_id)
    hr_cfg = get_or_create_hr_settings(db, target_user)

    try:
        res = await discover_domain_emails(
            domain=payload.domain,
            company_name=payload.company_name,
            sector=payload.sector,
            hunter_api_key=hr_cfg.hunter_api_key or "",
            apollo_api_key=hr_cfg.apollo_api_key or "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    contacts_to_save = []
    for item in res["contacts"]:
        contacts_to_save.append({
            "company": res["company"],
            "domain": res["domain"],
            "hr_name": item["hr_name"],
            "hr_role": item["hr_role"],
            "email": item["email"],
            "sector": res["sector"],
            "company_type": "Startup",
            "location": "Global / Remote",
            "open_roles": [f"{SECTOR_LABELS.get(res['sector'], 'DeepTech')} Engineer"],
            "careers_url": item.get("careers_url") or f"https://{res['domain']}/careers",
            "source": item["source"],
            "verification_status": item["verification_status"],
            "confidence_score": item["confidence_score"],
            "notes": f"On-demand domain lookup for {res['domain']}",
        })

    db_stats = _upsert_hr_contacts(db, contacts_to_save) if contacts_to_save else {"newly_added": 0, "updated": 0}

    return {
        "success": True,
        "company": res["company"],
        "domain": res["domain"],
        "sector": res["sector"],
        "mx_valid": res["mx_valid"],
        "found_count": len(contacts_to_save),
        "newly_added": db_stats["newly_added"],
        "contacts": contacts_to_save,
        "message": (
            f"Found {len(contacts_to_save)} live email(s) for {res['domain']}."
            if contacts_to_save
            else f"No public email addresses exposed in static HTML on {res['domain']} (MX valid: {res['mx_valid']}). Add a Hunter.io/Apollo key in Settings or add a known HR email manually."
        ),
    }


@router.post("/contacts")
def add_manual_hr_contact(
    payload: ManualHRContactRequest,
    db: Session = Depends(get_db),
):
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@", 1)[1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    sec = payload.sector.strip().lower()
    if sec not in SECTOR_LABELS:
        sec = "ai"

    dom = normalize_domain(email)
    stats = _upsert_hr_contacts(
        db,
        [
            {
                "company": payload.company.strip(),
                "domain": dom,
                "hr_name": (payload.hr_name or "Talent Acquisition Team").strip(),
                "hr_role": (payload.hr_role or "HR & Recruiting").strip(),
                "email": email,
                "sector": sec,
                "location": (payload.location or "Global / Remote").strip(),
                "open_roles": payload.open_roles or [f"{SECTOR_LABELS[sec]} Engineer"],
                "careers_url": (payload.careers_url or f"https://{dom}/careers").strip(),
                "source": "Manual",
                "verification_status": "mx_verified",
                "confidence_score": 95,
            }
        ],
    )
    saved = db.query(HRContact).filter(HRContact.email == email).first()
    return {"success": True, "stats": stats, "contact": saved.to_dict() if saved else None}


@router.delete("/contacts/{contact_id}")
def delete_hr_contact(contact_id: str, db: Session = Depends(get_db)):
    contact = db.query(HRContact).filter(HRContact.id == contact_id).first()
    if not contact:
        raise HTTPException(status_code=404, detail="HR contact not found.")
    db.delete(contact)
    db.commit()
    return {"success": True, "deleted_id": contact_id}


@router.get("/settings")
def get_hr_settings(
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    rec = get_or_create_hr_settings(db, target_user)
    return {"settings": _serialize_settings(rec)}


@router.put("/settings")
def update_hr_settings(
    payload: HRSettingsUpdateRequest,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    rec = get_or_create_hr_settings(db, target_user)

    if payload.smtp_host is not None:
        rec.smtp_host = payload.smtp_host.strip() or "smtp.gmail.com"
    if payload.smtp_port is not None:
        rec.smtp_port = payload.smtp_port
    if payload.smtp_user is not None:
        rec.smtp_user = payload.smtp_user.strip()
    if payload.clear_smtp_password:
        rec.smtp_password = ""
    elif payload.smtp_password is not None and payload.smtp_password.strip() and not payload.smtp_password.strip().startswith("***"):
        rec.smtp_password = payload.smtp_password.strip()

    if payload.sender_name is not None:
        rec.sender_name = payload.sender_name.strip()

    if payload.clear_hunter_api_key:
        rec.hunter_api_key = ""
    elif payload.hunter_api_key is not None and payload.hunter_api_key.strip() and not payload.hunter_api_key.strip().startswith("***"):
        rec.hunter_api_key = payload.hunter_api_key.strip()

    if payload.clear_apollo_api_key:
        rec.apollo_api_key = ""
    elif payload.apollo_api_key is not None and payload.apollo_api_key.strip() and not payload.apollo_api_key.strip().startswith("***"):
        rec.apollo_api_key = payload.apollo_api_key.strip()

    if payload.default_resume_source in ("auto", "uploaded", "iim_pdf", "iim_docx"):
        rec.default_resume_source = payload.default_resume_source
    if payload.default_iim_theme in ("classic", "executive", "tech"):
        rec.default_iim_theme = payload.default_iim_theme
    if payload.email_subject_template is not None and payload.email_subject_template.strip():
        rec.email_subject_template = payload.email_subject_template.strip()
    if payload.email_body_template is not None and payload.email_body_template.strip():
        rec.email_body_template = payload.email_body_template
    if payload.preview_before_send is not None:
        rec.preview_before_send = payload.preview_before_send

    db.commit()
    db.refresh(rec)
    return {"success": True, "settings": _serialize_settings(rec)}


@router.post("/test-smtp")
def verify_smtp_credentials(
    payload: TestSMTPRequest = TestSMTPRequest(),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    rec = get_or_create_hr_settings(db, target_user)

    host = (payload.smtp_host or rec.smtp_host or "smtp.gmail.com").strip()
    port = int(payload.smtp_port or rec.smtp_port or 587)
    user = (payload.smtp_user or rec.smtp_user or "").strip()
    raw_pw = (payload.smtp_password or "").strip()
    password = rec.smtp_password if (not raw_pw or raw_pw.startswith("***")) else raw_pw

    return test_smtp_connection(host, port, user, password or "")


@router.post("/preview-email")
def preview_hr_email(
    payload: EmailPreviewRequest,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    contact = db.query(HRContact).filter(HRContact.id == payload.contact_id).first()
    if not contact:
        raise HTTPException(status_code=404, detail="HR contact not found.")

    hr_cfg = get_or_create_hr_settings(db, target_user)
    profile = db.query(UserProfile).filter(UserProfile.id == target_user).first()

    res_source = payload.resume_source or hr_cfg.default_resume_source or "auto"
    res_theme = payload.iim_theme or hr_cfg.default_iim_theme or "classic"
    resume_filename, resume_bytes, _, resolved_source = resolve_candidate_resume_attachment(
        db, target_user, resume_source=res_source, iim_theme=res_theme
    )

    subject, body = render_outreach_email(
        company=contact.company,
        sector=contact.sector,
        hr_name=contact.hr_name,
        open_roles=contact.open_roles or [],
        profile=profile,
        subject_template=hr_cfg.email_subject_template,
        body_template=hr_cfg.email_body_template,
        resume_filename=resume_filename,
        role_override=payload.role_override,
    )

    smtp_ready = bool((hr_cfg.smtp_host or "").strip() and (hr_cfg.smtp_user or "").strip() and (hr_cfg.smtp_password or "").strip())
    return {
        "contact": contact.to_dict(),
        "subject": subject,
        "body": body,
        "resume_filename": resume_filename,
        "resume_size_kb": round(len(resume_bytes) / 1024, 1),
        "resolved_resume_source": resolved_source,
        "smtp_configured": smtp_ready,
        "gmail_draft_url": build_gmail_compose_url(contact.email, subject, body),
        "mailto_url": build_mailto_url(contact.email, subject, body),
    }


@router.post("/send-email")
def send_email_to_hr(
    payload: SendHREmailRequest,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    contact = db.query(HRContact).filter(HRContact.id == payload.contact_id).first()
    if not contact:
        raise HTTPException(status_code=404, detail="HR contact not found.")

    hr_cfg = get_or_create_hr_settings(db, target_user)
    profile = db.query(UserProfile).filter(UserProfile.id == target_user).first()

    res_source = payload.resume_source or hr_cfg.default_resume_source or "auto"
    res_theme = payload.iim_theme or hr_cfg.default_iim_theme or "classic"
    resume_filename, resume_bytes, _, resolved_source = resolve_candidate_resume_attachment(
        db, target_user, resume_source=res_source, iim_theme=res_theme
    )

    subject, body = render_outreach_email(
        company=contact.company,
        sector=contact.sector,
        hr_name=contact.hr_name,
        open_roles=contact.open_roles or [],
        profile=profile,
        subject_template=hr_cfg.email_subject_template,
        body_template=hr_cfg.email_body_template,
        resume_filename=resume_filename,
        role_override=payload.role_override,
        custom_subject=payload.custom_subject,
        custom_body=payload.custom_body,
    )

    delivery = send_hr_email_with_resume(
        recipient_email=contact.email,
        subject=subject,
        body=body,
        resume_filename=resume_filename,
        resume_bytes=resume_bytes,
        smtp_host=hr_cfg.smtp_host or "smtp.gmail.com",
        smtp_port=hr_cfg.smtp_port or 587,
        smtp_user=hr_cfg.smtp_user or "",
        smtp_password=hr_cfg.smtp_password or "",
        sender_name=hr_cfg.sender_name or (profile.full_name if profile else ""),
    )

    log_rec = HROutreachLog(
        id=f"hrmail_{uuid.uuid4().hex[:12]}",
        user_id=target_user,
        hr_contact_id=contact.id,
        recipient_email=contact.email,
        company=contact.company,
        sector=contact.sector,
        subject=subject,
        body=body,
        resume_filename=resume_filename,
        resume_source=resolved_source,
        delivery_method=delivery.get("delivery_method", "smtp"),
        status=delivery.get("status", "sent"),
        error_detail=delivery.get("error", ""),
    )
    db.add(log_rec)
    db.commit()
    db.refresh(log_rec)

    return {
        "success": delivery.get("success", False),
        "delivery_method": delivery.get("delivery_method"),
        "status": delivery.get("status"),
        "message": delivery.get("message") or delivery.get("error") or "Processed outreach request.",
        "error": delivery.get("error"),
        "gmail_draft_url": delivery.get("gmail_draft_url"),
        "mailto_url": delivery.get("mailto_url"),
        "resume_filename": resume_filename,
        "resolved_resume_source": resolved_source,
        "log": log_rec.to_dict(),
    }


@router.get("/outreach-logs")
def get_hr_outreach_logs(
    limit: int = Query(50, ge=1, le=200),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    logs = (
        db.query(HROutreachLog)
        .filter(HROutreachLog.user_id == target_user)
        .order_by(desc(HROutreachLog.sent_at))
        .limit(limit)
        .all()
    )
    return {
        "count": len(logs),
        "logs": [lg.to_dict() for lg in logs],
    }
