import re
import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import asc, desc
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models.hr_contact import HROutreachLog, NearbyStartup
from backend.models.job import Job
from backend.models.match import Match
from backend.models.profile import UserProfile
from backend.models.resume import Resume
from backend.routes.hr_radar import get_or_create_hr_settings
from backend.routes.profile import resolve_target_user_id
from backend.routes.resumes import get_active_resume_for_user
from backend.schemas.job import JobListResponse, JobMatchOut, JobOut, JobStatsResponse, ManualJobCreate
from backend.services.dedup import generate_fingerprint
from backend.services.hr_outreach import (
    render_outreach_email,
    resolve_candidate_resume_attachment,
    send_hr_email_with_resume,
)
from backend.services.ingestion.aggregator import IngestionAggregator
from backend.services.ingestion.local_nearby_jobs import (
    cleanup_legacy_job_rows,
    discover_and_persist_local_and_remote_jobs,
)
from backend.services.job_search import (
    evaluate_geo_and_quality,
    matches_company_filter,
    parse_search_query,
    score_job_search,
)
from backend.services.matching_engine import evaluate_job_match
from backend.services.stale_checker import verify_job_links

router = APIRouter(prefix="/api", tags=["jobs"])


class DiscoverNearMeRequest(BaseModel):
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    city: Optional[str] = None
    radius_km: float = Field(default=50.0, ge=5.0, le=250.0)
    run_remote_ingest: bool = True


class JobEmailApplyRequest(BaseModel):
    recipient_email: Optional[str] = None
    custom_subject: Optional[str] = None
    custom_body: Optional[str] = None
    resume_source: Optional[str] = None
    iim_theme: Optional[str] = None


def _build_job_match(
    db: Session,
    job: Job,
    active_resume: Optional[Resume],
    matches_map: dict,
) -> tuple[Optional[JobMatchOut], bool]:
    if not active_resume:
        return None, False
    created = False
    m_rec = matches_map.get(job.id)
    if not m_rec:
        ev = evaluate_job_match(job.description, active_resume.to_dict())
        m_rec = Match(
            job_id=job.id,
            resume_id=active_resume.id,
            keyword_score=ev["keyword_score"],
            semantic_score=ev["semantic_score"],
            blended_score=ev["blended_score"],
            gap_list=ev["gap_list"],
        )
        db.add(m_rec)
        matches_map[job.id] = m_rec
        created = True

    return (
        JobMatchOut(
            keyword_score=round(m_rec.keyword_score, 1),
            semantic_score=round(m_rec.semantic_score, 1),
            blended_score=round(m_rec.blended_score, 1),
            gap_list=m_rec.gap_list or [],
        ),
        created,
    )


@router.get("/jobs", response_model=JobListResponse)
def list_jobs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None, description="Tokenized smart search across title, company, location, and description"),
    company: Optional[str] = Query(None, description="Filter by company name"),
    near: Optional[str] = Query(None, description="User city/country for Near Me & regional remote ranking"),
    user_lat: Optional[float] = Query(None, ge=-90, le=90),
    user_lon: Optional[float] = Query(None, ge=-180, le=180),
    radius_km: float = Query(50.0, ge=5.0, le=250.0),
    near_me_only: bool = Query(False, description="Limit to local jobs near user plus accessible Worldwide/Regional remote jobs"),
    remote_type: Optional[str] = Query(None, description="remote, hybrid, or on-site"),
    category: Optional[str] = Query(None, description="Job category"),
    is_internship: Optional[bool] = Query(None, description="Filter for internships only"),
    source: Optional[str] = Query(None, description="Filter by source"),
    min_match_score: Optional[float] = Query(None, description="Filter jobs with blended match score >= min_match_score"),
    sort_by: str = Query(
        "relevance_desc",
        description="relevance_desc, distance_asc, match_score_desc, posted_date_desc, posted_date_asc, title_asc",
    ),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    query = db.query(Job).filter(Job.is_active == True, Job.primary_source != "Google Forms")

    if remote_type and remote_type.lower() != "all":
        query = query.filter(Job.remote_type == remote_type.lower())

    if category and category.lower() != "all":
        query = query.filter(Job.category == category)

    if is_internship is not None:
        query = query.filter(Job.is_internship == is_internship)

    if source and source.lower() != "all":
        query = query.filter(Job.primary_source.ilike(f"%{source.strip()}%"))

    if sort_by == "posted_date_asc":
        query = query.order_by(asc(Job.posted_date))
    elif sort_by == "title_asc":
        query = query.order_by(asc(Job.title))
    else:
        query = query.order_by(desc(Job.posted_date))

    candidate_jobs = query.all()

    # Load known nearby startup coordinates once for exact Haversine distance
    startup_coords = {
        s.name.strip().lower(): (s.latitude, s.longitude)
        for s in db.query(NearbyStartup).all()
        if s.name and s.latitude is not None and s.longitude is not None
    }

    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    active_resume = get_active_resume_for_user(db, target_user)
    matches_map = {}
    if active_resume:
        existing_matches = db.query(Match).filter(Match.resume_id == active_resume.id).all()
        matches_map = {m.job_id: m for m in existing_matches}

    parsed_query = parse_search_query(search)
    need_full_resume_eval = min_match_score is not None or sort_by == "match_score_desc"
    new_matches = False
    scored_entries = []

    for job in candidate_jobs:
        job_dict = job.to_dict()

        comp_ok, comp_score = matches_company_filter(job_dict.get("company", ""), company)
        if not comp_ok:
            continue

        search_ok, search_score = score_job_search(job_dict, parsed_query)
        if not search_ok:
            continue

        geo_info = evaluate_geo_and_quality(
            job_dict,
            near=near,
            user_lat=user_lat,
            user_lon=user_lon,
            radius_km=radius_km,
            startup_coords=startup_coords,
        )

        if near_me_only and not geo_info["near_me_eligible"]:
            continue

        cached_match = matches_map.get(job.id)
        match_out = None
        if need_full_resume_eval and active_resume:
            match_out, created = _build_job_match(db, job, active_resume, matches_map)
            new_matches = new_matches or created
            if min_match_score is not None and (not match_out or match_out.blended_score < min_match_score):
                continue
        elif cached_match:
            match_out = JobMatchOut(
                keyword_score=round(cached_match.keyword_score, 1),
                semantic_score=round(cached_match.semantic_score, 1),
                blended_score=round(cached_match.blended_score, 1),
                gap_list=cached_match.gap_list or [],
            )

        resume_bonus = (match_out.blended_score * 0.25) if match_out else 0.0
        total_relevance = round(
            search_score + comp_score + geo_info["geo_quality_score"] + resume_bonus,
            2,
        )

        job_dict["distance_km"] = geo_info["distance_km"]
        job_dict["location_match"] = geo_info["location_match"]
        job_dict["relevance_score"] = total_relevance
        job_dict["match"] = match_out

        scored_entries.append((job, job_dict))

    if sort_by == "match_score_desc":
        scored_entries.sort(
            key=lambda pair: (
                pair[1]["match"].blended_score if pair[1]["match"] else -1.0,
                pair[1]["relevance_score"] or 0.0,
            ),
            reverse=True,
        )
    elif sort_by == "distance_asc":
        scored_entries.sort(
            key=lambda pair: (
                0 if pair[1]["distance_km"] is not None else (1 if pair[1]["location_match"] else 2),
                pair[1]["distance_km"] if pair[1]["distance_km"] is not None else 999999.0,
                -(pair[1]["relevance_score"] or 0.0),
            )
        )
    elif sort_by == "posted_date_asc":
        scored_entries.sort(key=lambda pair: pair[1]["posted_date"] or "")
    elif sort_by == "title_asc":
        scored_entries.sort(key=lambda pair: (pair[1]["title"] or "").lower())
    elif sort_by == "posted_date_desc":
        scored_entries.sort(key=lambda pair: pair[1]["posted_date"] or "", reverse=True)
    else:
        # Default: smart relevance (Search + Company + Remote/Local Near-Me + Quality + Freshness)
        scored_entries.sort(
            key=lambda pair: (
                pair[1]["relevance_score"] or 0.0,
                pair[1]["posted_date"] or "",
            ),
            reverse=True,
        )

    total = len(scored_entries)
    total_pages = (total + page_size - 1) // page_size if total > 0 else 1
    offset = (page - 1) * page_size
    page_slice = scored_entries[offset : offset + page_size]

    # Lazily compute resume match for paginated slice only when not already computed
    items_out = []
    for job, job_dict in page_slice:
        if active_resume and job_dict["match"] is None:
            match_out, created = _build_job_match(db, job, active_resume, matches_map)
            new_matches = new_matches or created
            job_dict["match"] = match_out
        items_out.append(job_dict)

    if new_matches:
        db.commit()

    return JobListResponse(
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[JobOut.model_validate(item) for item in items_out],
    )


@router.post("/jobs/discover-near-me")
async def discover_near_me_and_remote(
    payload: DiscoverNearMeRequest,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """
    Resolves user location (GPS, city name, or live IP fallback), ingests local
    jobs from nearby startups/companies, and refreshes live remote feeds.
    """
    client_ip = request.client.host if request.client else ""
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        client_ip = forwarded_for.split(",")[0].strip()

    result = await discover_and_persist_local_and_remote_jobs(
        db,
        latitude=payload.latitude,
        longitude=payload.longitude,
        city=payload.city,
        radius_km=payload.radius_km,
        client_ip=client_ip,
        run_remote_ingest=payload.run_remote_ingest,
    )

    # Persist resolved location to profile when empty so Home/Auto-Applier stay synced
    resolved_city = (result.get("location") or {}).get("city", "").strip()
    if resolved_city:
        target_user = resolve_target_user_id(user_id, x_user_id, authorization)
        prof = db.query(UserProfile).filter(UserProfile.id == target_user).first()
        if prof and not (prof.location or "").strip():
            prof.location = resolved_city[:120]
            db.commit()

    return result


@router.post("/jobs/cleanup")
def run_legacy_jobs_cleanup(db: Session = Depends(get_db)):
    """Cleans legacy misclassified arbeitnow/Threads/Google Forms rows."""
    stats = cleanup_legacy_job_rows(db)
    return {"success": True, "cleanup": stats}


def _extract_job_contact_email(job: Job) -> str:
    for url in (job.apply_urls or []):
        clean = str(url or "").strip()
        if clean.lower().startswith("mailto:"):
            addr = clean[7:].split("?", 1)[0].strip()
            if "@" in addr:
                return addr
    m = re.search(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9-.]+", job.description or "")
    return m.group(0) if m else ""


@router.post("/jobs/{job_id}/email-apply")
def email_apply_from_listing(
    job_id: str,
    payload: JobEmailApplyRequest = JobEmailApplyRequest(),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """Sends a 1-click application email with attached resume for a listing with HR email."""
    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job listing not found.")

    recipient_email = (payload.recipient_email or _extract_job_contact_email(job)).strip().lower()
    if not recipient_email or "@" not in recipient_email:
        raise HTTPException(status_code=400, detail="No direct HR email address found on this listing.")

    hr_cfg = get_or_create_hr_settings(db, target_user)
    profile = db.query(UserProfile).filter(UserProfile.id == target_user).first()

    res_source = payload.resume_source or hr_cfg.default_resume_source or "auto"
    res_theme = payload.iim_theme or hr_cfg.default_iim_theme or "classic"
    resume_filename, resume_bytes, _, resolved_source = resolve_candidate_resume_attachment(
        db, target_user, resume_source=res_source, iim_theme=res_theme
    )

    subject, body = render_outreach_email(
        company=job.company,
        sector=job.category or "engineering",
        hr_name="Hiring Team",
        open_roles=[job.title],
        profile=profile,
        subject_template=hr_cfg.email_subject_template,
        body_template=hr_cfg.email_body_template,
        resume_filename=resume_filename,
        role_override=job.title,
        custom_subject=payload.custom_subject,
        custom_body=payload.custom_body,
    )

    delivery = send_hr_email_with_resume(
        recipient_email=recipient_email,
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
        id=f"jobmail_{uuid.uuid4().hex[:12]}",
        user_id=target_user,
        hr_contact_id=f"job:{job.id}",
        recipient_email=recipient_email,
        company=job.company,
        sector=(job.category or "ai")[:64],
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
        "message": delivery.get("message") or delivery.get("error") or "Processed application email.",
        "gmail_draft_url": delivery.get("gmail_draft_url"),
        "mailto_url": delivery.get("mailto_url"),
        "recipient_email": recipient_email,
        "resume_filename": resume_filename,
        "log": log_rec.to_dict(),
    }


@router.get("/jobs/stats", response_model=JobStatsResponse)
def get_stats(db: Session = Depends(get_db)):
    active_jobs = db.query(Job).filter(Job.is_active == True, Job.primary_source != "Google Forms").all()
    total = len(active_jobs)
    remote_cnt = sum(1 for j in active_jobs if j.remote_type == "remote")
    intern_cnt = sum(1 for j in active_jobs if j.is_internship)

    source_breakdown = {}
    cat_breakdown = {}

    for j in active_jobs:
        for s in (j.sources or [j.primary_source]):
            source_breakdown[s] = source_breakdown.get(s, 0) + 1
        cat = j.category or "General"
        cat_breakdown[cat] = cat_breakdown.get(cat, 0) + 1

    return JobStatsResponse(
        total_jobs=total,
        active_jobs=total,
        remote_jobs=remote_cnt,
        internship_jobs=intern_cnt,
        sources=source_breakdown,
        categories=cat_breakdown,
    )


@router.get("/jobs/categories")
def get_categories(db: Session = Depends(get_db)):
    categories = (
        db.query(Job.category)
        .filter(Job.is_active == True, Job.primary_source != "Google Forms")
        .distinct()
        .all()
    )
    return [c[0] for c in categories if c[0]]


@router.post("/jobs/manual", response_model=JobOut)
def create_manual_job(data: ManualJobCreate, db: Session = Depends(get_db)):
    fp = generate_fingerprint(data.title, data.company, data.location)
    urls = [data.apply_url] if data.apply_url else []

    job = Job(
        title=data.title.strip(),
        company=data.company.strip(),
        location=data.location.strip() if data.location else "Unknown",
        remote_type=data.remote_type.lower(),
        category=data.category or "General",
        is_internship=data.is_internship,
        description=data.description.strip(),
        apply_urls=urls,
        sources=["manual"],
        primary_source="manual",
        salary_range=data.salary_range,
        fingerprint=fp,
        is_active=True,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return JobOut.model_validate(job.to_dict())


@router.post("/ingest")
@router.post("/jobs/ingest")
async def trigger_ingestion(limit_per_source: int = 40, db: Session = Depends(get_db)):
    cleanup_legacy_job_rows(db)
    aggregator = IngestionAggregator(db)
    result = await aggregator.run(limit_per_source=limit_per_source)
    return result


@router.post("/jobs/{job_id}/verify-link")
async def check_link(job_id: str, db: Session = Depends(get_db)):
    result = await verify_job_links(db, job_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result
