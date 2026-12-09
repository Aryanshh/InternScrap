import logging
import mimetypes
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, Header, HTTPException, Query, UploadFile, File
from fastapi.responses import Response
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models.resume import Resume
from backend.models.job import Job
from backend.models.match import Match
from backend.routes.profile import resolve_target_user_id
from backend.services.resume_parser import parse_resume
from backend.services.matching_engine import evaluate_job_match

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["resumes"])


def get_active_resume_for_user(db: Session, user_id: Optional[str]) -> Optional[Resume]:
    """Resolves the active resume for a user, falling back cleanly to shared legacy resumes."""
    target = (user_id or "Aryanshh").strip()
    scoped = (
        db.query(Resume)
        .filter(Resume.is_active == True, Resume.user_id == target)
        .order_by(Resume.created_at.desc())
        .first()
    )
    if scoped:
        return scoped
    return (
        db.query(Resume)
        .filter(Resume.is_active == True)
        .order_by(Resume.created_at.desc())
        .first()
    )


@router.post("/resumes/upload")
async def upload_resume(
    file: UploadFile = File(...),
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    
    filename_lower = file.filename.lower()
    if not (filename_lower.endswith(".pdf") or filename_lower.endswith(".docx") or filename_lower.endswith(".txt")):
        raise HTTPException(status_code=400, detail="Supported formats: PDF, DOCX, TXT")

    contents = await file.read()
    if len(contents) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    parsed_result = parse_resume(contents, file.filename)
    if not parsed_result["raw_text"]:
        raise HTTPException(status_code=400, detail="Could not extract text from uploaded document")

    # Deactivate existing resumes for this user only
    prev_ids = [
        r.id for r in db.query(Resume).filter(Resume.user_id == target_user).all()
    ]
    if prev_ids:
        db.query(Resume).filter(Resume.user_id == target_user).update(
            {Resume.is_active: False}, synchronize_session=False
        )
        db.query(Match).filter(Match.resume_id.in_(prev_ids)).delete(synchronize_session=False)

    inferred_type = file.content_type or mimetypes.guess_type(file.filename)[0] or "application/octet-stream"
    new_resume = Resume(
        user_id=target_user,
        filename=file.filename,
        raw_text=parsed_result["raw_text"],
        parsed_json=parsed_result["parsed_json"],
        file_data=contents,
        content_type=inferred_type,
        is_active=True
    )
    db.add(new_resume)
    db.commit()
    db.refresh(new_resume)

    return new_resume.to_dict()


@router.get("/resumes/active/download")
def download_active_resume(
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    resume = get_active_resume_for_user(db, target_user)
    if not resume or not resume.file_data:
        raise HTTPException(status_code=404, detail="No binary file stored for active resume.")
    media = resume.content_type or mimetypes.guess_type(resume.filename)[0] or "application/octet-stream"
    return Response(
        content=resume.file_data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{resume.filename}"'},
    )


@router.get("/resumes/{resume_id}/download")
def download_resume_by_id(resume_id: str, db: Session = Depends(get_db)):
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume or not resume.file_data:
        raise HTTPException(status_code=404, detail="Resume file not found.")
    media = resume.content_type or mimetypes.guess_type(resume.filename)[0] or "application/octet-stream"
    return Response(
        content=resume.file_data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{resume.filename}"'},
    )

@router.get("/resumes/active")
def get_active_resume(
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    resume = get_active_resume_for_user(db, target_user)
    if not resume:
        return None
    return resume.to_dict()

@router.get("/resumes")
def list_resumes(
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    user_resumes = (
        db.query(Resume)
        .filter(Resume.user_id == target_user)
        .order_by(Resume.created_at.desc())
        .all()
    )
    if user_resumes:
        return [r.to_dict() for r in user_resumes]
    resumes = db.query(Resume).order_by(Resume.created_at.desc()).all()
    return [r.to_dict() for r in resumes]

@router.post("/resumes/{resume_id}/activate")
def activate_resume(
    resume_id: str,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")

    target_user = resume.user_id or resolve_target_user_id(user_id, x_user_id, authorization)
    owner_ids = [
        r.id for r in db.query(Resume).filter(Resume.user_id == target_user).all()
    ]
    if owner_ids:
        db.query(Resume).filter(Resume.user_id == target_user).update(
            {Resume.is_active: False}, synchronize_session=False
        )
        db.query(Match).filter(Match.resume_id.in_(owner_ids)).delete(synchronize_session=False)
    resume.user_id = target_user
    resume.is_active = True
    db.commit()
    return resume.to_dict()

@router.get("/jobs/{job_id}/match")
def get_job_match(
    job_id: str,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    resume = get_active_resume_for_user(db, target_user)
    if not resume:
        return {"error": "No active resume uploaded"}

    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    # Check match cache
    cached = db.query(Match).filter(Match.job_id == job_id, Match.resume_id == resume.id).first()
    if cached:
        return cached.to_dict()

    evaluation = evaluate_job_match(job.description, resume.to_dict())
    new_match = Match(
        job_id=job.id,
        resume_id=resume.id,
        keyword_score=evaluation["keyword_score"],
        semantic_score=evaluation["semantic_score"],
        blended_score=evaluation["blended_score"],
        gap_list=evaluation["gap_list"]
    )
    db.add(new_match)
    db.commit()
    db.refresh(new_match)

    res = new_match.to_dict()
    res["matched_skills"] = evaluation["matched_skills"]
    res["disclaimer"] = evaluation["disclaimer"]
    return res

@router.get("/matches")
def get_all_matches(
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """
    Returns map of job_id -> match stats for all active jobs against the active resume.
    Computes matches if not yet in cache.
    """
    target_user = resolve_target_user_id(user_id, x_user_id, authorization)
    resume = get_active_resume_for_user(db, target_user)
    if not resume:
        return {}

    resume_dict = resume.to_dict()
    jobs = db.query(Job).filter(Job.is_active == True).all()
    cached_matches = {m.job_id: m for m in db.query(Match).filter(Match.resume_id == resume.id).all()}

    results = {}
    for job in jobs:
        if job.id in cached_matches:
            results[job.id] = cached_matches[job.id].to_dict()
        else:
            ev = evaluate_job_match(job.description, resume_dict)
            match_rec = Match(
                job_id=job.id,
                resume_id=resume.id,
                keyword_score=ev["keyword_score"],
                semantic_score=ev["semantic_score"],
                blended_score=ev["blended_score"],
                gap_list=ev["gap_list"]
            )
            db.add(match_rec)
            cached_matches[job.id] = match_rec
            results[job.id] = match_rec.to_dict()

    db.commit()
    return results
