"""
FastAPI routes for Location-Based Live Startup Map & Direct Outreach.
Detects user location, discovers nearby startups with Phone, Email, and LinkedIn,
and integrates directly with the 1-Click Resume Email Outreach engine.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models.hr_contact import HRContact, HROutreachLog, NearbyStartup
from backend.models.profile import UserProfile
from backend.models.resume import Resume
from backend.routes.hr_radar import _serialize_settings, get_or_create_hr_settings
from backend.routes.profile import resolve_target_user_id
from backend.services.hr_outreach import (
    build_gmail_compose_url,
    build_mailto_url,
    render_outreach_email,
    resolve_candidate_resume_attachment,
    send_hr_email_with_resume,
)
from backend.services.ingestion.hr_finder import SECTOR_LABELS, normalize_domain
from backend.services.ingestion.nearby_startups import (
    discover_nearby_startups,
    haversine_km,
    resolve_city_coordinates,
    resolve_ip_location,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/nearby", tags=["Nearby Startups Map"])


class NearbyDiscoverRequest(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    radius_km: float = Field(default=30.0, ge=1.0, le=200.0)
    sector: str = "all"


class NearbyEmailPreviewRequest(BaseModel):
    recipient_email: Optional[str] = None
    role_override: Optional[str] = None
    resume_source: Optional[str] = None
    iim_theme: Optional[str] = None


class NearbySendEmailRequest(BaseModel):
    recipient_email: Optional[str] = None
    role_override: Optional[str] = None
    custom_subject: Optional[str] = None
    custom_body: Optional[str] = None
    resume_source: Optional[str] = None
    iim_theme: Optional[str] = None


def _upsert_nearby_startups(db: Session, items: List[Dict[str, Any]]) -> List[NearbyStartup]:
    existing_all = db.query(NearbyStartup).all()
    by_key = {(s.name.lower(), (s.domain or "").lower()): s for s in existing_all}

    existing_hr = db.query(HRContact).all()
    hr_by_email = {c.email.lower(): c for c in existing_hr if c.email}

    saved_records: List[NearbyStartup] = []
    now = datetime.now(timezone.utc)

    for item in items:
        name = (item.get("name") or "").strip()
        if not name:
            continue
        domain = (item.get("domain") or normalize_domain(item.get("website_url") or item.get("email") or "")).lower()
        key = (name.lower(), domain)
        email = (item.get("email") or "").strip().lower()

        # Sync into HRContact if an email exists so HR Radar & Map stay unified
        linked_hr_id = None
        if email and "@" in email:
            hr_rec = hr_by_email.get(email)
            if not hr_rec:
                hr_rec = HRContact(
                    id=f"hr_{uuid.uuid4().hex[:12]}",
                    company=name,
                    domain=domain or normalize_domain(email),
                    hr_name=item.get("hr_name") or "Talent & Recruiting Team",
                    hr_role=item.get("hr_role") or "HR & Recruiting",
                    email=email,
                    sector=(item.get("sector") or "ai"),
                    company_type="Startup",
                    location=item.get("address") or item.get("city") or "Nearby",
                    open_roles=list(item.get("open_roles") or []),
                    careers_url=item.get("website_url") or "",
                    source=item.get("source") or "Startup Map",
                    verification_status=item.get("verification_status") or "live_map",
                    confidence_score=85,
                    last_verified_at=now,
                )
                db.add(hr_rec)
                db.flush()
                hr_by_email[email] = hr_rec
            linked_hr_id = hr_rec.id

        rec = by_key.get(key)
        if rec:
            rec.latitude = float(item["latitude"])
            rec.longitude = float(item["longitude"])
            if item.get("phone") and not rec.phone:
                rec.phone = item["phone"]
            if email and not rec.email:
                rec.email = email
            if item.get("linkedin_url") and not rec.linkedin_url:
                rec.linkedin_url = item["linkedin_url"]
            if item.get("website_url") and not rec.website_url:
                rec.website_url = item["website_url"]
            if item.get("address") and not rec.address:
                rec.address = item["address"]
            if linked_hr_id:
                rec.hr_contact_id = linked_hr_id
            rec.updated_at = now
        else:
            rec = NearbyStartup(
                id=f"map_{uuid.uuid4().hex[:12]}",
                name=name,
                domain=domain,
                sector=(item.get("sector") or "ai"),
                latitude=float(item["latitude"]),
                longitude=float(item["longitude"]),
                address=item.get("address") or "",
                city=item.get("city") or "",
                phone=item.get("phone") or "",
                email=email,
                linkedin_url=item.get("linkedin_url") or "",
                website_url=item.get("website_url") or "",
                hr_name=item.get("hr_name") or "Talent & Recruiting Team",
                hr_role=item.get("hr_role") or "HR & Recruiting",
                open_roles=list(item.get("open_roles") or []),
                source=item.get("source") or "OpenStreetMap Live",
                verification_status=item.get("verification_status") or "live_map",
                hr_contact_id=linked_hr_id,
            )
            db.add(rec)
            by_key[key] = rec
        saved_records.append(rec)

    db.commit()
    for r in saved_records:
        db.refresh(r)
    return saved_records


def _serialize_startups(
    db: Session,
    records: List[NearbyStartup],
    user_id: str,
    ref_lat: Optional[float] = None,
    ref_lon: Optional[float] = None,
) -> List[Dict[str, Any]]:
    logs = (
        db.query(HROutreachLog)
        .filter(HROutreachLog.user_id == user_id)
        .order_by(desc(HROutreachLog.sent_at))
        .all()
    )
    outreach_by_email: Dict[str, HROutreachLog] = {}
    for lg in logs:
        k = (lg.recipient_email or "").lower()
        if k and k not in outreach_by_email:
            outreach_by_email[k] = lg

    results = []
    for rec in records:
        d = rec.to_dict()
        d["sector_label"] = SECTOR_LABELS.get(rec.sector, "AI & Tech")
        if ref_lat is not None and ref_lon is not None:
            d["distance_km"] = haversine_km(ref_lat, ref_lon, rec.latitude, rec.longitude)
        else:
            d["distance_km"] = None
        lg = outreach_by_email.get((rec.email or "").lower())
        d["outreach"] = (
            {
                "status": lg.status,
                "delivery_method": lg.delivery_method,
                "sent_at": lg.sent_at.isoformat() if lg.sent_at else None,
                "resume_filename": lg.resume_filename,
            }
            if lg
            else None
        )
        results.append(d)

    if ref_lat is not None and ref_lon is not None:
        results.sort(key=lambda x: (x["distance_km"] if x["distance_km"] is not None else 99999.0))
    return results


@router.get("/detect-location")
async def detect_user_location(request: Request):
    """IP-based location fallback when browser GPS permission is unavailable."""
    forwarded = request.headers.get("x-forwarded-for", "")
    client_ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "")
    loc = await resolve_ip_location(client_ip)
    return {"success": True, **loc}


@router.get("/geocode")
async def geocode_location(q: str = Query(..., min_length=2)):
    """Converts a city or neighborhood name into coordinates for map centering."""
    res = await resolve_city_coordinates(q)
    if not res:
        raise HTTPException(status_code=404, detail=f"Could not find coordinates for '{q}'.")
    return {"success": True, **res}


@router.post("/discover")
async def discover_startups_near_location(
    payload: NearbyDiscoverRequest,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    """Finds live startups near (latitude, longitude), enriches contacts, and persists pins."""
    target_user = resolve_target_user_id(user_id, x_user_id)
    hr_cfg = get_or_create_hr_settings(db, target_user)

    res = await discover_nearby_startups(
        lat=payload.latitude,
        lon=payload.longitude,
        radius_km=payload.radius_km,
        sector=payload.sector,
        hunter_api_key=hr_cfg.hunter_api_key or "",
        apollo_api_key=hr_cfg.apollo_api_key or "",
    )

    saved = _upsert_nearby_startups(db, res["startups"])
    serialized = _serialize_startups(
        db, saved, target_user, ref_lat=payload.latitude, ref_lon=payload.longitude
    )

    active_resume = (
        db.query(Resume)
        .filter(Resume.is_active == True)
        .order_by(Resume.created_at.desc())
        .first()
    )

    return {
        "success": True,
        "center": res["center"],
        "radius_km": payload.radius_km,
        "count": len(serialized),
        "osm_live_count": res["osm_live_count"],
        "startups": serialized,
        "settings": _serialize_settings(hr_cfg),
        "active_resume": {
            "id": active_resume.id if active_resume else None,
            "filename": active_resume.filename if active_resume else None,
            "has_binary": bool(active_resume and active_resume.file_data),
        },
    }


@router.get("/startups")
def list_nearby_startups(
    latitude: Optional[float] = Query(None),
    longitude: Optional[float] = Query(None),
    radius_km: float = Query(50.0, ge=1.0, le=500.0),
    sector: str = Query("all"),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    records = db.query(NearbyStartup).all()

    sec_clean = (sector or "all").strip().lower()
    if sec_clean != "all":
        records = [r for r in records if (r.sector or "").lower() == sec_clean]

    if latitude is not None and longitude is not None:
        records = [
            r for r in records
            if haversine_km(latitude, longitude, r.latitude, r.longitude) <= radius_km
        ]

    serialized = _serialize_startups(db, records, target_user, ref_lat=latitude, ref_lon=longitude)
    hr_cfg = get_or_create_hr_settings(db, target_user)
    active_resume = (
        db.query(Resume)
        .filter(Resume.is_active == True)
        .order_by(Resume.created_at.desc())
        .first()
    )

    return {
        "count": len(serialized),
        "startups": serialized,
        "settings": _serialize_settings(hr_cfg),
        "active_resume": {
            "id": active_resume.id if active_resume else None,
            "filename": active_resume.filename if active_resume else None,
            "has_binary": bool(active_resume and active_resume.file_data),
        },
    }


@router.post("/startups/{startup_id}/preview-email")
def preview_startup_email(
    startup_id: str,
    payload: NearbyEmailPreviewRequest = NearbyEmailPreviewRequest(),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    startup = db.query(NearbyStartup).filter(NearbyStartup.id == startup_id).first()
    if not startup:
        raise HTTPException(status_code=404, detail="Startup not found.")

    recipient = (payload.recipient_email or startup.email or "").strip().lower()
    if not recipient or "@" not in recipient:
        raise HTTPException(status_code=400, detail="This startup has no email address yet. Enter an email address to compose.")

    hr_cfg = get_or_create_hr_settings(db, target_user)
    profile = db.query(UserProfile).filter(UserProfile.id == target_user).first()

    res_source = payload.resume_source or hr_cfg.default_resume_source or "auto"
    res_theme = payload.iim_theme or hr_cfg.default_iim_theme or "classic"
    resume_filename, resume_bytes, _, resolved_source = resolve_candidate_resume_attachment(
        db, target_user, resume_source=res_source, iim_theme=res_theme
    )

    subject, body = render_outreach_email(
        company=startup.name,
        sector=startup.sector,
        hr_name=startup.hr_name,
        open_roles=startup.open_roles or [],
        profile=profile,
        subject_template=hr_cfg.email_subject_template,
        body_template=hr_cfg.email_body_template,
        resume_filename=resume_filename,
        role_override=payload.role_override,
    )

    smtp_ready = bool((hr_cfg.smtp_host or "").strip() and (hr_cfg.smtp_user or "").strip() and (hr_cfg.smtp_password or "").strip())
    return {
        "startup": startup.to_dict(),
        "recipient_email": recipient,
        "subject": subject,
        "body": body,
        "resume_filename": resume_filename,
        "resume_size_kb": round(len(resume_bytes) / 1024, 1),
        "resolved_resume_source": resolved_source,
        "smtp_configured": smtp_ready,
        "gmail_draft_url": build_gmail_compose_url(recipient, subject, body),
        "mailto_url": build_mailto_url(recipient, subject, body),
    }


@router.post("/startups/{startup_id}/send-email")
def send_email_to_nearby_startup(
    startup_id: str,
    payload: NearbySendEmailRequest = NearbySendEmailRequest(),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id)
    startup = db.query(NearbyStartup).filter(NearbyStartup.id == startup_id).first()
    if not startup:
        raise HTTPException(status_code=404, detail="Startup not found.")

    recipient = (payload.recipient_email or startup.email or "").strip().lower()
    if not recipient or "@" not in recipient:
        raise HTTPException(status_code=400, detail="No valid email address found for this startup. Enter an email in Preview to send.")

    # Persist manually supplied email onto startup record if previously empty
    if payload.recipient_email and not startup.email:
        startup.email = recipient

    hr_cfg = get_or_create_hr_settings(db, target_user)
    profile = db.query(UserProfile).filter(UserProfile.id == target_user).first()

    res_source = payload.resume_source or hr_cfg.default_resume_source or "auto"
    res_theme = payload.iim_theme or hr_cfg.default_iim_theme or "classic"
    resume_filename, resume_bytes, _, resolved_source = resolve_candidate_resume_attachment(
        db, target_user, resume_source=res_source, iim_theme=res_theme
    )

    subject, body = render_outreach_email(
        company=startup.name,
        sector=startup.sector,
        hr_name=startup.hr_name,
        open_roles=startup.open_roles or [],
        profile=profile,
        subject_template=hr_cfg.email_subject_template,
        body_template=hr_cfg.email_body_template,
        resume_filename=resume_filename,
        role_override=payload.role_override,
        custom_subject=payload.custom_subject,
        custom_body=payload.custom_body,
    )

    delivery = send_hr_email_with_resume(
        recipient_email=recipient,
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
        hr_contact_id=startup.hr_contact_id,
        recipient_email=recipient,
        company=startup.name,
        sector=startup.sector,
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
