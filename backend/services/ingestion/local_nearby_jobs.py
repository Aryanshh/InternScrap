"""
Location-aware local & remote job discovery engine.
Resolves user GPS, typed city, or IP geolocation, discovers nearby startups and
actively hiring companies via OpenStreetMap Overpass + directory + website enrichment,
and persists their open roles into the searchable Jobs table alongside fresh remote feeds.
"""

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models.hr_contact import NearbyStartup
from backend.models.job import Job
from backend.services.dedup import generate_fingerprint
from backend.services.ingestion.adzuna import AdzunaSource
from backend.services.ingestion.aggregator import IngestionAggregator
from backend.services.ingestion.hr_finder import SECTOR_LABELS, normalize_domain
from backend.services.ingestion.nearby_startups import (
    discover_nearby_startups,
    haversine_km,
    resolve_city_coordinates,
    resolve_ip_location,
    reverse_geocode_coordinates,
)
from backend.services.ingestion.remotive import detect_internship
from backend.services.ingestion.threads_scanner import _extract_company_from_post

logger = logging.getLogger(__name__)

NON_TECH_TRADE_KEYWORDS = (
    "elektriker",
    "schichtleiter",
    "verpackung",
    "wärmepumpe",
    "lagermitarbeiter",
    "pflegekraft",
    "steuerfachangestellt",
    "tischler",
    "kraftfahrer",
    "zahnmedizinisch",
    "kommissionierer",
    "anlagenmechaniker",
)


def _infer_local_work_mode(startup: Dict[str, Any], role_title: str) -> str:
    combined = f"{role_title} {startup.get('address', '')} {startup.get('sector', '')}".lower()
    if "remote" in combined:
        return "remote"
    if "hybrid" in combined:
        return "hybrid"
    return "on-site"


def _persist_nearby_startup_jobs(
    db: Session,
    startups: List[Dict[str, Any]],
    city_label: str,
) -> int:
    """Upserts Job records for local nearby startups & their open roles."""
    existing_jobs = db.query(Job).filter(Job.is_active == True).all()
    by_fp = {j.fingerprint: j for j in existing_jobs}
    added_or_updated = 0
    now = datetime.now(timezone.utc)

    for s in startups:
        company = (s.get("name") or "").strip()
        if not company:
            continue

        roles = [str(r).strip() for r in (s.get("open_roles") or []) if str(r).strip()]
        if not roles:
            sector_label = SECTOR_LABELS.get((s.get("sector") or "ai").lower(), "Tech & AI")
            if s.get("is_actively_hiring") or s.get("email") or s.get("website_url"):
                roles = [f"{sector_label} Engineer / Intern"]
            else:
                continue

        city = (s.get("city") or city_label or "Nearby").strip()
        address = (s.get("address") or city).strip()
        loc_display = address if city.lower() in address.lower() else f"{address}, {city}"
        website_url = (s.get("website_url") or "").strip()
        email = (s.get("email") or "").strip()
        linkedin_url = (s.get("linkedin_url") or "").strip()
        phone = (s.get("phone") or "").strip()
        sector = (s.get("sector") or "ai").lower()
        category = SECTOR_LABELS.get(sector, "Engineering")
        dist = s.get("distance_km")

        apply_urls: List[str] = []
        if website_url:
            apply_urls.append(website_url)
        if email:
            apply_urls.append(f"mailto:{email}")
        if linkedin_url and linkedin_url not in apply_urls:
            apply_urls.append(linkedin_url)

        contact_parts = []
        if email:
            contact_parts.append(f"Direct HR/Careers Email: {email}")
        if phone:
            contact_parts.append(f"Phone: {phone}")
        if linkedin_url:
            contact_parts.append(f"LinkedIn: {linkedin_url}")
        if dist is not None:
            contact_parts.append(f"Distance from your location: {dist} km")

        for role_title in roles[:3]:
            fp = generate_fingerprint(role_title, company, city)
            remote_type = _infer_local_work_mode(s, role_title)
            is_intern = any(
                tok in role_title.lower()
                for tok in ("intern", "internship", "trainee", "fellow", "graduate")
            )
            desc = (
                f"{company} is a verified {s.get('entity_type', 'startup').replace('_', ' ')} "
                f"located near {loc_display} hiring for {role_title}.\n"
                + ("\n".join(contact_parts) if contact_parts else "")
            ).strip()

            existing = by_fp.get(fp)
            if existing:
                existing.location = loc_display[:255]
                existing.description = desc
                existing.apply_urls = apply_urls or existing.apply_urls
                existing.posted_date = now
                if "nearby_local" not in (existing.sources or []):
                    existing.sources = list(existing.sources or []) + ["nearby_local"]
                added_or_updated += 1
            else:
                job = Job(
                    title=role_title[:255],
                    company=company[:255],
                    location=loc_display[:255],
                    remote_type=remote_type,
                    category=category[:100],
                    is_internship=is_intern,
                    description=desc,
                    apply_urls=apply_urls,
                    sources=["nearby_local"],
                    primary_source="nearby_local",
                    posted_date=now,
                    salary_range=None,
                    fingerprint=fp,
                    is_active=True,
                )
                db.add(job)
                by_fp[fp] = job
                added_or_updated += 1

    db.commit()
    return added_or_updated


def _extract_ats_board_target(startup: Dict[str, Any]) -> Optional[tuple[str, str]]:
    """Extracts ('greenhouse'|'lever', board_slug) from startup URLs if present."""
    urls = [
        str(startup.get("careers_url") or ""),
        str(startup.get("website_url") or ""),
    ]
    for raw_url in urls:
        clean = raw_url.strip()
        if not clean:
            continue
        parsed = urlparse(clean if "://" in clean else f"https://{clean}")
        host = (parsed.hostname or "").lower()
        parts = [p for p in (parsed.path or "").split("/") if p]
        if ("greenhouse.io" in host) and parts:
            return ("greenhouse", parts[0])
        if ("lever.co" in host) and parts:
            return ("lever", parts[0])
    return None


async def fetch_ats_jobs_for_startups(
    db: Session,
    startups: List[Dict[str, Any]],
) -> int:
    """Fetches live public job postings from Greenhouse/Lever boards for nearby startups."""
    targets: List[tuple[Dict[str, Any], str, str]] = []
    seen_slugs = set()
    for s in startups:
        extracted = _extract_ats_board_target(s)
        if not extracted:
            continue
        provider, slug = extracted
        key = (provider, slug.lower())
        if key not in seen_slugs:
            seen_slugs.add(key)
            targets.append((s, provider, slug))

    if not targets:
        return 0

    existing_fps = {
        j.fingerprint: j for j in db.query(Job).filter(Job.is_active == True).all()
    }
    saved = 0
    now = datetime.now(timezone.utc)

    async def _fetch_one(client: httpx.AsyncClient, startup: Dict[str, Any], provider: str, slug: str):
        if provider == "greenhouse":
            url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
        else:
            url = f"https://api.lever.co/v0/postings/{slug}"
        try:
            resp = await client.get(url)
            if resp.status_code != 200:
                return []
            payload = resp.json()
            raw_list = payload.get("jobs", []) if provider == "greenhouse" else (payload if isinstance(payload, list) else [])
            out = []
            for item in raw_list[:15]:
                if provider == "greenhouse":
                    title = (item.get("title") or "").strip()
                    loc = ((item.get("location") or {}).get("name") or startup.get("city") or "India").strip()
                    apply_url = (item.get("absolute_url") or "").strip()
                else:
                    title = (item.get("text") or "").strip()
                    cats = item.get("categories") or {}
                    loc = (cats.get("location") or startup.get("city") or "India").strip()
                    apply_url = (item.get("hostedUrl") or item.get("applyUrl") or "").strip()
                if title and apply_url:
                    out.append((startup, provider, title, loc, apply_url))
            return out
        except Exception as exc:
            logger.debug(f"ATS board fetch skipped for {provider}/{slug}: {exc}")
            return []

    async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
        batches = await asyncio.gather(
            *[_fetch_one(client, s, p, slug) for s, p, slug in targets[:10]]
        )

    for rows in batches:
        for startup, provider, title, loc, apply_url in rows:
            company = (startup.get("name") or "").strip()
            fp = generate_fingerprint(title, company, loc)
            if fp in existing_fps:
                continue
            loc_lower = loc.lower()
            r_type = "remote" if "remote" in loc_lower else ("hybrid" if "hybrid" in loc_lower else "on-site")
            job = Job(
                title=title[:255],
                company=company[:255],
                location=loc[:255],
                remote_type=r_type,
                category=SECTOR_LABELS.get((startup.get("sector") or "ai").lower(), "Engineering"),
                is_internship=detect_internship(title, ""),
                description=f"Live {provider.title()} career board opening at {company} ({loc}). Apply directly: {apply_url}",
                apply_urls=[apply_url],
                sources=["nearby_local", provider],
                primary_source="nearby_local",
                posted_date=now,
                fingerprint=fp,
                is_active=True,
            )
            db.add(job)
            existing_fps[fp] = job
            saved += 1

    if saved:
        db.commit()
    return saved


def cleanup_legacy_job_rows(db: Session) -> Dict[str, int]:
    """
    Backfills legacy rows in the jobs table:
    - Deactivates leftover Google Forms postings and German blue-collar trade spam
    - Fixes Arbeitnow remote_type values mislabeled as on-site
    - Backfills real company names on Threads posts currently labeled with @handle
    """
    stats = {
        "deactivated_google_forms": 0,
        "deactivated_foreign_trades": 0,
        "fixed_remote_types": 0,
        "backfilled_threads_companies": 0,
    }

    active_jobs = db.query(Job).filter(Job.is_active == True).all()
    for job in active_jobs:
        if job.primary_source == "Google Forms":
            job.is_active = False
            stats["deactivated_google_forms"] += 1
            continue

        title_lower = (job.title or "").lower()
        loc_lower = (job.location or "").lower()

        if job.primary_source == "arbeitnow":
            if any(tok in title_lower for tok in NON_TECH_TRADE_KEYWORDS):
                job.is_active = False
                stats["deactivated_foreign_trades"] += 1
                continue

            if job.remote_type == "on-site":
                if any(tok in loc_lower or tok in title_lower for tok in ("remote", "homeoffice", "home office", "anywhere")):
                    job.remote_type = "remote"
                    stats["fixed_remote_types"] += 1
                elif "hybrid" in loc_lower or "hybrid" in title_lower:
                    job.remote_type = "hybrid"
                    stats["fixed_remote_types"] += 1

        if job.primary_source == "Threads" and (job.company or "").startswith("@"):
            extracted = _extract_company_from_post(job.description or job.title or "", job.company)
            if extracted and not extracted.startswith("@"):
                job.company = extracted[:255]
                stats["backfilled_threads_companies"] += 1

    db.commit()
    return stats


async def discover_and_persist_local_and_remote_jobs(
    db: Session,
    *,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    city: Optional[str] = None,
    radius_km: float = 50.0,
    client_ip: str = "",
    run_remote_ingest: bool = True,
) -> Dict[str, Any]:
    """
    Resolves user location (GPS -> city query -> IP fallback), cleans legacy rows,
    ingests live local startup & ATS jobs near that location, refreshes remote job
    boards (including country-aware Adzuna if configured), and returns discovery stats.
    """
    cleanup_stats = cleanup_legacy_job_rows(db)
    resolved_city = (city or "").strip()
    resolved_country = ""
    lat = latitude
    lon = longitude

    if (lat is None or lon is None) and resolved_city:
        geo = await resolve_city_coordinates(resolved_city)
        if geo:
            lat = geo["latitude"]
            lon = geo["longitude"]
            resolved_city = geo.get("city") or resolved_city

    if lat is None or lon is None:
        ip_loc = await resolve_ip_location(client_ip=client_ip)
        lat = ip_loc["latitude"]
        lon = ip_loc["longitude"]
        ip_label = (ip_loc.get("label") or "").replace("(Default Hub)", "").strip()
        resolved_city = resolved_city or ip_loc.get("city") or ip_label or "Detected Location"
        resolved_country = ip_loc.get("country") or (
            ip_label.split(",")[-1].strip() if "," in ip_label else ""
        )
    elif not resolved_city:
        resolved_city = await reverse_geocode_coordinates(lat, lon)

    # 1. Discover nearby startups & local companies with live enrichment
    try:
        nearby_items = await discover_nearby_startups(
            latitude=lat,
            longitude=lon,
            radius_km=radius_km,
            sector="all",
            entity_type="all",
            hiring_only=False,
            enrich_live=True,
        )
    except Exception as exc:
        logger.warning(f"Nearby discovery fallback to DB startups: {exc}")
        nearby_items = []

    # Also include any saved NearbyStartup records within radius
    db_startups = db.query(NearbyStartup).all()
    seen_names = {(s.get("name") or "").lower() for s in nearby_items}
    for rec in db_startups:
        if rec.name.lower() in seen_names:
            continue
        dist = round(haversine_km(lat, lon, rec.latitude, rec.longitude), 2)
        if dist <= radius_km:
            nearby_items.append(
                {
                    "name": rec.name,
                    "domain": rec.domain or normalize_domain(rec.website_url or rec.email or ""),
                    "sector": rec.sector,
                    "entity_type": rec.entity_type,
                    "is_actively_hiring": rec.is_actively_hiring,
                    "latitude": rec.latitude,
                    "longitude": rec.longitude,
                    "distance_km": dist,
                    "address": rec.address or rec.city,
                    "city": rec.city,
                    "phone": rec.phone,
                    "email": rec.email,
                    "linkedin_url": rec.linkedin_url,
                    "website_url": rec.website_url,
                    "open_roles": rec.open_roles or [],
                }
            )

    local_jobs_saved = _persist_nearby_startup_jobs(db, nearby_items, resolved_city)
    ats_jobs_saved = await fetch_ats_jobs_for_startups(db, nearby_items)

    # 2. Optional country-aware Adzuna search when credentials are configured
    adzuna_added = 0
    if settings.ADZUNA_APP_ID and settings.ADZUNA_APP_KEY and (resolved_country or resolved_city):
        try:
            country_key = resolved_country or ("india" if "india" in resolved_city.lower() else "us")
            local_adzuna = AdzunaSource(country_code=country_key, where=resolved_city.split(",")[0])
            adzuna_jobs = await local_adzuna.fetch_jobs(limit=25)
            existing_fps = {j.fingerprint for j in db.query(Job.fingerprint).all()}
            for norm in adzuna_jobs:
                fp = generate_fingerprint(norm.title, norm.company, norm.location)
                if fp not in existing_fps:
                    db.add(
                        Job(
                            title=norm.title,
                            company=norm.company,
                            location=norm.location,
                            remote_type=norm.remote_type,
                            category=norm.category,
                            is_internship=norm.is_internship,
                            description=norm.description,
                            apply_urls=norm.apply_urls,
                            sources=norm.sources,
                            primary_source=norm.primary_source,
                            posted_date=norm.posted_date,
                            salary_range=norm.salary_range,
                            fingerprint=fp,
                            is_active=True,
                        )
                    )
                    existing_fps.add(fp)
                    adzuna_added += 1
            if adzuna_added:
                db.commit()
        except Exception as exc:
            logger.debug(f"Country-aware Adzuna fetch notice: {exc}")

    # 3. Refresh global & regional remote job feeds
    ingest_summary: Dict[str, Any] = {}
    if run_remote_ingest:
        aggregator = IngestionAggregator(db)
        ingest_summary = await aggregator.run(limit_per_source=35)

    return {
        "success": True,
        "location": {
            "city": resolved_city,
            "country": resolved_country,
            "latitude": round(float(lat), 5),
            "longitude": round(float(lon), 5),
            "radius_km": radius_km,
        },
        "nearby_companies_found": len(nearby_items),
        "local_jobs_saved": local_jobs_saved + ats_jobs_saved + adzuna_added,
        "cleanup": cleanup_stats,
        "remote_ingest": ingest_summary,
    }
