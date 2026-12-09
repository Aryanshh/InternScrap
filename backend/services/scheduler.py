import logging
import asyncio
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from backend.database import SessionLocal
from backend.config import settings
from backend.models.job import Job
from backend.models.profile import UserProfile
from backend.models.resume import Resume
from backend.models.match import Match
from backend.services.ingestion.aggregator import IngestionAggregator
from backend.services.matching_engine import evaluate_job_match
from backend.services.email_digest import render_digest_html, send_email_digest, save_digest_record
from backend.routes.threads_radar import THREADS_RADAR_CONFIG, execute_threads_scan

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()

scheduler_state = {
    "is_running": False,
    "interval_hours": 4,
    "last_run": None,
    "last_run_stats": {
        "new_jobs_ingested": 0,
        "high_matches_found": 0,
        "digest_sent": False
    },
    "alert_min_score": 60.0 # Blended score threshold for email alerts
}

async def execute_sync_and_digest(min_score: float = 60.0, skip_ingest: bool = False) -> Dict[str, Any]:
    """
    Executes a complete ingestion and alert cycle:
    1. Ingests fresh listings across ToS-compliant APIs.
    2. Matches newly found listings against candidate's active resume.
    3. Triggers email digest if high-match listings are found.
    """
    logger.info("Scheduler: Starting background sync and digest job...")
    db = SessionLocal()
    stats = {
        "new_jobs_ingested": 0,
        "high_matches_found": 0,
        "digest_sent": False,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

    try:
        # 1. Run Aggregator Ingestion
        if not skip_ingest:
            aggregator = IngestionAggregator(db)
            ingest_res = await aggregator.run(limit_per_source=20)
            stats["new_jobs_ingested"] = ingest_res.get("new_jobs_added", ingest_res.get("created", 0))

        # 2. Check for active resume and candidate profile
        active_resume = db.query(Resume).filter(Resume.is_active == True).order_by(Resume.created_at.desc()).first()
        if not active_resume:
            logger.info("Scheduler: No active resume found. Ingestion complete, skipping digest.")
            scheduler_state["last_run"] = datetime.now(timezone.utc).isoformat()
            scheduler_state["last_run_stats"] = stats
            return stats

        profile = None
        if getattr(active_resume, "user_id", None):
            profile = db.query(UserProfile).filter(UserProfile.id == active_resume.user_id).first()
        if not profile:
            profile = db.query(UserProfile).filter(UserProfile.id == "Aryanshh").first()

        resume_dict = active_resume.to_dict()
        candidate_name = (profile.full_name if profile and profile.full_name else "Candidate").strip()
        if candidate_name == "Candidate" and active_resume.raw_text:
            first_line = active_resume.raw_text.splitlines()[0].strip()
            if first_line and len(first_line) < 40:
                candidate_name = first_line
        candidate_headline = (
            profile.headline
            if profile and profile.headline
            else "Software Engineer & Machine Learning Enthusiast"
        )
        recipient_email = (
            (profile.email if profile and profile.email else "")
            or settings.SMTP_USER
            or "candidate@example.com"
        ).strip()

        # 3. Preload cached matches (avoid N+1 queries) and score active jobs
        all_jobs = (
            db.query(Job)
            .filter(Job.is_active == True, Job.primary_source != "Google Forms")
            .all()
        )
        matches_by_job = {
            m.job_id: m
            for m in db.query(Match).filter(Match.resume_id == active_resume.id).all()
        }
        high_match_jobs = []
        new_matches_to_add = []

        for j in all_jobs:
            m_rec = matches_by_job.get(j.id)

            if not m_rec:
                eval_res = evaluate_job_match(j.description, resume_dict)
                m_rec = Match(
                    job_id=j.id,
                    resume_id=active_resume.id,
                    keyword_score=eval_res["keyword_score"],
                    semantic_score=eval_res["semantic_score"],
                    blended_score=eval_res["blended_score"],
                    gap_list=eval_res["gap_list"]
                )
                new_matches_to_add.append(m_rec)
                matches_by_job[j.id] = m_rec

            if m_rec.blended_score >= min_score:
                j_dict = j.to_dict()
                j_dict["match"] = m_rec.to_dict()
                high_match_jobs.append(j_dict)

        if new_matches_to_add:
            db.add_all(new_matches_to_add)
            db.commit()

        # Sort high match jobs by score descending
        high_match_jobs.sort(key=lambda x: x["match"]["blended_score"], reverse=True)
        stats["high_matches_found"] = len(high_match_jobs)

        # 4. Generate & Deliver Email Digest
        if high_match_jobs:
            html = render_digest_html(
                candidate_name=candidate_name,
                candidate_headline=candidate_headline,
                high_match_jobs=high_match_jobs[:8]
            )
            save_digest_record(html, len(high_match_jobs))
            send_email_digest(
                subject=f"InternScrap Alert: {len(high_match_jobs)} High-Match Listings Found!",
                html_content=html,
                recipient=recipient_email,
            )
            stats["digest_sent"] = True
            logger.info(f"Scheduler: Successfully compiled and sent digest with {len(high_match_jobs)} high-match jobs.")
        else:
            logger.info("Scheduler: No jobs met the high-match threshold.")

        scheduler_state["last_run"] = datetime.now(timezone.utc).isoformat()
        scheduler_state["last_run_stats"] = stats
        return stats

    except Exception as e:
        logger.exception(f"Scheduler error during sync: {e}")
        stats["error"] = str(e)
        return stats
    finally:
        db.close()

async def execute_scheduled_threads_scan() -> Dict[str, Any]:
    """Periodic background task scanning Meta Threads for Graphic, Tech, and Project leads."""
    logger.info("Scheduler: Starting periodic Threads Opportunity Radar scan...")
    db = SessionLocal()
    try:
        return await execute_threads_scan(
            db,
            scan_mode="auto",
            limit=25,
            send_alerts=True,
        )
    except Exception as exc:
        logger.exception(f"Scheduler error during Threads scan: {exc}")
        return {"success": False, "error": str(exc)}
    finally:
        db.close()

async def execute_keep_alive_ping() -> Dict[str, Any]:
    """
    Pings the public backend URL every 9 minutes to keep the Render free tier
    service awake 24/7 and prevent idle spin-down.
    """
    import os
    import httpx
    target_url = (
        os.getenv("RENDER_EXTERNAL_URL")
        or (f"https://{os.getenv('RENDER_EXTERNAL_HOSTNAME').strip()}" if os.getenv("RENDER_EXTERNAL_HOSTNAME") else None)
        or os.getenv("BACKEND_URL")
        or os.getenv("KEEP_ALIVE_URL")
    )
    if not target_url:
        return {"status": "skipped", "reason": "No RENDER_EXTERNAL_URL or BACKEND_URL configured."}

    clean_url = target_url.strip().rstrip("/")
    ping_url = f"{clean_url}/api/health"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(ping_url)
            logger.info(f"Keep-alive self-ping to {ping_url}: HTTP {resp.status_code}")
            return {"status": "ok", "url": ping_url, "code": resp.status_code}
    except Exception as exc:
        logger.warning(f"Keep-alive self-ping notice: {exc}")
        return {"status": "error", "url": ping_url, "detail": str(exc)}

def start_scheduler():
    """Starts the APScheduler background thread."""
    if not scheduler.running:
        scheduler.add_job(
            execute_sync_and_digest,
            trigger=IntervalTrigger(hours=scheduler_state["interval_hours"]),
            id="periodic_job_sync",
            name="Periodic Ingestion & Email Digest Alert",
            replace_existing=True
        )
        scheduler.add_job(
            execute_scheduled_threads_scan,
            trigger=IntervalTrigger(minutes=THREADS_RADAR_CONFIG["scan_interval_minutes"]),
            id="periodic_threads_scan",
            name="Periodic Threads Opportunity Radar (Project, Internship, Tech, Collab, Graphic)",
            replace_existing=True
        )
        scheduler.add_job(
            execute_keep_alive_ping,
            trigger=IntervalTrigger(minutes=9),
            id="render_keep_alive_ping",
            name="Render 24/7 Keep-Alive Self-Pinger",
            replace_existing=True
        )
        scheduler.start()
        scheduler_state["is_running"] = True
        logger.info("APScheduler started successfully with 24/7 keep-alive monitor.")

def shutdown_scheduler():
    """Gracefully shuts down APScheduler."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        scheduler_state["is_running"] = False
        logger.info("APScheduler shut down gracefully.")

def get_scheduler_status() -> Dict[str, Any]:
    """Returns current status and scheduled jobs."""
    job = scheduler.get_job("periodic_job_sync") if scheduler.running else None
    next_run = job.next_run_time.isoformat() if job and job.next_run_time else None
    
    return {
        "is_running": scheduler.running,
        "interval_hours": scheduler_state["interval_hours"],
        "next_run_time": next_run,
        "last_run": scheduler_state["last_run"],
        "last_run_stats": scheduler_state["last_run_stats"],
        "alert_min_score": scheduler_state["alert_min_score"]
    }
