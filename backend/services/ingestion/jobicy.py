import html
import logging
from datetime import datetime, timezone
from typing import List

import httpx
from dateutil import parser as date_parser

from backend.services.ingestion.base import BaseJobSource, NormalizedJob
from backend.services.ingestion.remotive import detect_internship

logger = logging.getLogger(__name__)


class JobicySource(BaseJobSource):
    """Live global and regional remote jobs from Jobicy API v2."""

    source_name = "jobicy"
    API_URL = "https://jobicy.com/api/v2/remote-jobs"

    async def fetch_jobs(self, limit: int = 50) -> List[NormalizedJob]:
        jobs: List[NormalizedJob] = []
        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=True,
                headers={"User-Agent": "InternScrap/1.0 (+https://internscrap.local)"},
            ) as client:
                resp = await client.get(self.API_URL, params={"count": min(limit, 50)})
                if resp.status_code != 200:
                    logger.error(f"Jobicy API returned status {resp.status_code}")
                    return jobs

                data = resp.json()
                raw_jobs = data.get("jobs", [])[:limit]

                for item in raw_jobs:
                    if not isinstance(item, dict):
                        continue
                    title = html.unescape(str(item.get("jobTitle") or "")).strip()
                    company = html.unescape(str(item.get("companyName") or "")).strip()
                    if not title or not company:
                        continue

                    geo = html.unescape(str(item.get("jobGeo") or "Anywhere")).strip()
                    if geo.lower() in {"anywhere", "worldwide", ""}:
                        location = "Worldwide (Remote)"
                    elif "remote" not in geo.lower():
                        location = f"{geo} (Remote)"
                    else:
                        location = geo

                    industries = [
                        html.unescape(str(ind)).strip()
                        for ind in (item.get("jobIndustry") or [])
                        if str(ind).strip()
                    ]
                    category = industries[0] if industries else "Remote Tech"
                    job_levels = [str(item.get("jobLevel") or "")] + [
                        str(x) for x in (item.get("jobLevelSlugs") or [])
                    ]
                    is_intern = detect_internship(title, category, job_levels)

                    apply_url = str(item.get("url") or "").strip()
                    description = html.unescape(
                        str(item.get("jobDescription") or item.get("jobExcerpt") or "")
                    ).strip()

                    s_min = item.get("salaryMin")
                    s_max = item.get("salaryMax")
                    cur = str(item.get("salaryCurrency") or "USD").strip()
                    period = str(item.get("salaryPeriod") or "").strip()
                    salary = None
                    if s_min and s_max:
                        salary = f"{cur} {int(s_min):,} - {int(s_max):,}" + (
                            f" / {period}" if period else ""
                        )
                    elif s_min:
                        salary = f"{cur} {int(s_min):,}+"

                    posted_dt = datetime.now(timezone.utc)
                    pub_date = item.get("pubDate")
                    if pub_date:
                        try:
                            posted_dt = date_parser.parse(str(pub_date))
                            if posted_dt.tzinfo is None:
                                posted_dt = posted_dt.replace(tzinfo=timezone.utc)
                        except Exception:
                            posted_dt = datetime.now(timezone.utc)

                    jobs.append(
                        NormalizedJob(
                            title=title,
                            company=company,
                            location=location,
                            remote_type="remote",
                            category=category,
                            is_internship=is_intern,
                            description=description,
                            apply_urls=[apply_url] if apply_url else [],
                            sources=[self.source_name],
                            primary_source=self.source_name,
                            posted_date=posted_dt,
                            salary_range=salary,
                        )
                    )
        except Exception as e:
            logger.error(f"Error fetching from Jobicy: {e}")
        return jobs
