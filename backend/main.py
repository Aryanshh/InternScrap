from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import settings
from backend.database import Base, init_db, SessionLocal
from backend.routes.jobs import router as jobs_router
from backend.routes.resumes import router as resumes_router
from backend.routes.tailoring import router as tailoring_router
from backend.routes.tracker import router as tracker_router
from backend.routes.scheduler import router as scheduler_router
from backend.routes.profile import router as profile_router
from backend.routes.auto_apply import router as auto_apply_router
from backend.routes.daily_apply import router as daily_apply_router
from backend.routes.google_forms import router as google_forms_router
from backend.routes.threads_radar import router as threads_radar_router
from backend.routes.hr_radar import router as hr_radar_router
from backend.routes.nearby_map import router as nearby_map_router
from backend.routes.auth import router as auth_router, seed_default_users
from backend.services.scheduler import start_scheduler, shutdown_scheduler
import backend.models # Ensure models are loaded

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize DB tables with resilience check
    init_db()

    # Seed default login accounts and profiles: Aryanshh, Nishtha
    from backend.routes.profile import seed_all_profiles
    from backend.models.job import Job
    db = SessionLocal()
    try:
        seed_default_users(db)
        seed_all_profiles(db)
        # Ensure fresh deployments immediately have initial opportunity leads
        if db.query(Job).count() == 0:
            import logging
            logging.getLogger(__name__).info("Fresh database detected. Seeding initial opportunities...")
            from backend.routes.threads_radar import execute_threads_scan
            await execute_threads_scan(db, scan_mode="auto", limit=30, send_alerts=False)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Default seeding notice: {e}")
    finally:
        db.close()
    import sys
    import os
    is_serverless = os.getenv("VERCEL") == "1" or os.getenv("AWS_LAMBDA_FUNCTION_NAME") is not None
    if "pytest" not in sys.modules and not is_serverless:
        start_scheduler()
    yield
    if "pytest" not in sys.modules and not is_serverless:
        shutdown_scheduler()

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Job & Internship Aggregator API with ToS-compliant multi-source ingestion",
    version="1.0.0",
    lifespan=lifespan
)

# CORS setup
cors_origins = settings.CORS_ORIGINS if isinstance(settings.CORS_ORIGINS, list) else [str(settings.CORS_ORIGINS)]

if "*" in cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?:\/\/.*$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(jobs_router)
app.include_router(resumes_router)
app.include_router(tailoring_router)
app.include_router(tracker_router)
app.include_router(scheduler_router)
app.include_router(profile_router)
app.include_router(auto_apply_router)
app.include_router(daily_apply_router)
app.include_router(google_forms_router)
app.include_router(threads_radar_router)
app.include_router(hr_radar_router)
app.include_router(nearby_map_router)
app.include_router(auth_router, prefix="/api/auth", tags=["auth"])

@app.get("/")
@app.get("/api")
@app.get("/api/health")
@app.get("/api/ping")
@app.get("/api/keep-alive")
def root():
    return {
        "app": settings.PROJECT_NAME,
        "status": "healthy",
        "docs": "/docs"
    }

@app.get("/api/db/status")
def db_status():
    from backend.database import engine, SessionLocal
    from backend.models.job import Job
    from backend.models.user import User
    dialect_name = engine.dialect.name
    driver_name = getattr(engine, "driver", "unknown")
    db = SessionLocal()
    try:
        job_count = db.query(Job).count()
        user_count = db.query(User).count()
        return {
            "status": "connected",
            "dialect": dialect_name,
            "driver": driver_name,
            "persistent": dialect_name == "postgresql",
            "counts": {
                "jobs": job_count,
                "users": user_count,
            }
        }
    except Exception as exc:
        return {
            "status": "error",
            "dialect": dialect_name,
            "detail": str(exc),
        }
    finally:
        db.close()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=True)
