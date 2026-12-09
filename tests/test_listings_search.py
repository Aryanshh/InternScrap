"""Tests for company filtering, tokenized smart search, Near-Me geo ranking, and remote sources."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.database import SessionLocal
from backend.main import app
from backend.models.job import Job
from backend.services.ingestion.arbeitnow import ArbeitnowSource
from backend.services.ingestion.himalayas import HimalayasSource
from backend.services.ingestion.jobicy import JobicySource
from backend.services.ingestion.threads_scanner import _extract_company_from_post
from backend.services.job_search import evaluate_geo_and_quality, parse_search_query, score_job_search


def test_tokenized_search_synonyms_and_negatives():
    parsed = parse_search_query('ai intern blr -sales')
    assert parsed["tokens"] == ["ai", "intern", "blr"]
    assert parsed["negatives"] == ["sales"]

    local_ai_job = {
        "title": "Machine Learning Intern",
        "company": "Sarvam AI",
        "location": "Indiranagar, Bengaluru",
        "remote_type": "on-site",
        "category": "Artificial Intelligence",
        "description": "Work on LLM fine-tuning and Python APIs.",
        "sources": ["nearby_local"],
        "primary_source": "nearby_local",
    }
    ok, score_ai = score_job_search(local_ai_job, parsed)
    assert ok is True
    assert score_ai > 40

    excluded_sales_job = {
        "title": "AI Sales Representative",
        "company": "GenericCorp",
        "location": "Bengaluru",
        "remote_type": "on-site",
        "category": "Sales",
        "description": "Outbound AI intern sales calls.",
        "sources": ["arbeitnow"],
        "primary_source": "arbeitnow",
    }
    ok_sales, _ = score_job_search(excluded_sales_job, parsed)
    assert ok_sales is False


def test_geo_and_quality_ranks_local_and_worldwide_above_foreign_onsite():
    now_iso = datetime.now(timezone.utc).isoformat()
    local_startup = {
        "title": "Autonomous Flight Engineer",
        "company": "Skylark Drones",
        "location": "Koramangala, Bengaluru",
        "remote_type": "on-site",
        "primary_source": "nearby_local",
        "apply_urls": ["https://skylarkdrones.com/careers"],
        "is_stale_link": False,
        "posted_date": now_iso,
    }
    worldwide_remote = {
        "title": "Senior Python AI Engineer",
        "company": "Mercor",
        "location": "Worldwide (Remote)",
        "remote_type": "remote",
        "primary_source": "himalayas",
        "apply_urls": ["https://mercor.com/apply"],
        "salary_range": "USD 120,000 - 160,000",
        "is_stale_link": False,
        "posted_date": now_iso,
    }
    foreign_onsite = {
        "title": "Elektriker (m/w/d)",
        "company": "Werk GmbH",
        "location": "Berlin, Germany",
        "remote_type": "on-site",
        "primary_source": "arbeitnow",
        "apply_urls": ["https://arbeitnow.com/job/1"],
        "is_stale_link": False,
        "posted_date": now_iso,
    }

    g_local = evaluate_geo_and_quality(local_startup, near="Bengaluru, India", user_lat=12.9716, user_lon=77.5946)
    g_remote = evaluate_geo_and_quality(worldwide_remote, near="Bengaluru, India", user_lat=12.9716, user_lon=77.5946)
    g_foreign = evaluate_geo_and_quality(foreign_onsite, near="Bengaluru, India", user_lat=12.9716, user_lon=77.5946)

    assert g_local["location_match"].startswith("Near You")
    assert g_remote["location_match"] == "Worldwide Remote"
    assert g_foreign["near_me_eligible"] is False
    assert g_local["geo_quality_score"] > g_remote["geo_quality_score"] > g_foreign["geo_quality_score"]


def test_threads_company_extraction():
    assert _extract_company_from_post("Tinfoil (YC P25) is hiring an applied AI engineer", "FrasiertheLion") == "Tinfoil"
    assert _extract_company_from_post("Looking for a freelance React dev for MVP", "indie_builder") == "@indie_builder (Threads)"


def test_api_company_filter_and_discover_near_me():
    client = TestClient(app)

    fake_discovery = {
        "success": True,
        "location": {
            "city": "Bengaluru",
            "country": "India",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "radius_km": 50.0,
        },
        "nearby_companies_found": 4,
        "local_jobs_saved": 6,
        "remote_ingest": {"status": "success", "new_jobs_added": 2},
    }

    with patch(
        "backend.routes.jobs.discover_and_persist_local_and_remote_jobs",
        new=AsyncMock(return_value=fake_discovery),
    ):
        res = client.post(
            "/api/jobs/discover-near-me",
            json={"city": "Bengaluru", "radius_km": 50, "run_remote_ingest": True},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["location"]["city"] == "Bengaluru"
        assert body["local_jobs_saved"] == 6

    # Ensure GET /api/jobs supports company & near parameters cleanly
    db = SessionLocal()
    try:
        fp = "test_sarvam_listing_fp_001"
        existing = db.query(Job).filter(Job.fingerprint == fp).first()
        if not existing:
            db.add(
                Job(
                    title="Applied LLM Engineer",
                    company="Sarvam AI Test",
                    location="Bengaluru, India",
                    remote_type="hybrid",
                    category="Artificial Intelligence",
                    is_internship=False,
                    description="Build multilingual voice and LLM models in Bengaluru.",
                    apply_urls=["https://sarvam.ai/careers"],
                    sources=["nearby_local"],
                    primary_source="nearby_local",
                    fingerprint=fp,
                    is_active=True,
                )
            )
            db.commit()

        r = client.get("/api/jobs", params={"company": "Sarvam AI Test", "near": "Bengaluru", "sort_by": "relevance_desc"})
        assert r.status_code == 200
        data = r.json()
        assert data["total"] >= 1
        assert data["items"][0]["company"] == "Sarvam AI Test"
        assert data["items"][0]["location_match"].startswith("Near You")
    finally:
        db.query(Job).filter(Job.fingerprint == "test_sarvam_listing_fp_001").delete()
        db.commit()
        db.close()


def test_source_parsers_smoke():
    assert HimalayasSource.source_name == "himalayas"
    assert JobicySource.source_name == "jobicy"
    assert ArbeitnowSource.source_name == "arbeitnow"


def test_adzuna_country_aware_and_ats_target_extraction():
    from backend.services.ingestion.adzuna import AdzunaSource
    from backend.services.ingestion.local_nearby_jobs import _extract_ats_board_target

    adz_in = AdzunaSource(country_code="India", where="Noida")
    assert adz_in.country_code == "in"
    assert "/jobs/in/search/1" in adz_in.API_URL

    assert _extract_ats_board_target({"website_url": "https://boards.greenhouse.io/sarvamai"}) == (
        "greenhouse",
        "sarvamai",
    )
    assert _extract_ats_board_target({"careers_url": "https://jobs.lever.co/skylark"}) == (
        "lever",
        "skylark",
    )
    assert _extract_ats_board_target({"website_url": "https://sarvam.ai"}) is None


def test_cleanup_legacy_jobs_and_direct_job_email_apply():
    from backend.models.hr_contact import HROutreachLog
    from backend.services.ingestion.local_nearby_jobs import cleanup_legacy_job_rows

    client = TestClient(app)
    db = SessionLocal()
    test_fps = [
        "test_cleanup_gf_01",
        "test_cleanup_trade_02",
        "test_cleanup_rem_03",
        "test_cleanup_thr_04",
        "test_email_job_05",
    ]
    created_log_ids = []
    try:
        db.query(Job).filter(Job.fingerprint.in_(test_fps)).delete(synchronize_session=False)
        db.commit()

        db.add_all(
            [
                Job(
                    title="Legacy Form",
                    company="FormCorp",
                    location="Remote",
                    remote_type="remote",
                    category="General",
                    description="Google Form",
                    apply_urls=["https://docs.google.com/forms/d/e/1"],
                    sources=["Google Forms"],
                    primary_source="Google Forms",
                    fingerprint=test_fps[0],
                    is_active=True,
                ),
                Job(
                    title="Elektriker (m/w/d)",
                    company="Haus GmbH",
                    location="Berlin, Germany",
                    remote_type="on-site",
                    category="Trades",
                    description="Install electrical cabinets",
                    apply_urls=["https://arbeitnow.com/1"],
                    sources=["arbeitnow"],
                    primary_source="arbeitnow",
                    fingerprint=test_fps[1],
                    is_active=True,
                ),
                Job(
                    title="Backend Python Dev",
                    company="Cosuno",
                    location="Berlin/Remote",
                    remote_type="on-site",
                    category="Engineering",
                    description="Python APIs",
                    apply_urls=["https://arbeitnow.com/2"],
                    sources=["arbeitnow"],
                    primary_source="arbeitnow",
                    fingerprint=test_fps[2],
                    is_active=True,
                ),
                Job(
                    title="[TECH] NovaAI is hiring engineers",
                    company="@founder_test (Threads)",
                    location="Remote / Online",
                    remote_type="remote",
                    category="Threads - Tech & Jobs",
                    description="NovaAI (YC W25) is hiring a founding AI engineer",
                    apply_urls=["https://nova.example.com"],
                    sources=["Threads"],
                    primary_source="Threads",
                    fingerprint=test_fps[3],
                    is_active=True,
                ),
                Job(
                    title="AI Intern",
                    company="TestLocalStartup",
                    location="Noida, India",
                    remote_type="on-site",
                    category="ai",
                    description="Local Noida AI internship. Email careers@testlocal.example.com",
                    apply_urls=["mailto:careers@testlocal.example.com"],
                    sources=["nearby_local"],
                    primary_source="nearby_local",
                    fingerprint=test_fps[4],
                    is_active=True,
                ),
            ]
        )
        db.commit()

        cleanup_legacy_job_rows(db)
        db.expire_all()

        gf = db.query(Job).filter(Job.fingerprint == test_fps[0]).first()
        tr = db.query(Job).filter(Job.fingerprint == test_fps[1]).first()
        rem = db.query(Job).filter(Job.fingerprint == test_fps[2]).first()
        thr = db.query(Job).filter(Job.fingerprint == test_fps[3]).first()
        em_job = db.query(Job).filter(Job.fingerprint == test_fps[4]).first()

        assert gf.is_active is False
        assert tr.is_active is False
        assert rem.remote_type == "remote"
        assert thr.company == "NovaAI"

        resp = client.post(f"/api/jobs/{em_job.id}/email-apply", headers={"X-User-Id": "Aryanshh"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["recipient_email"] == "careers@testlocal.example.com"
        assert body["log"]["company"] == "TestLocalStartup"
        created_log_ids.append(body["log"]["id"])
    finally:
        if created_log_ids:
            db.query(HROutreachLog).filter(HROutreachLog.id.in_(created_log_ids)).delete(
                synchronize_session=False
            )
        db.query(Job).filter(Job.fingerprint.in_(test_fps)).delete(synchronize_session=False)
        db.commit()
        db.close()
