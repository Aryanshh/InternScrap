import logging
from datetime import datetime, timezone
from typing import List

import httpx

from backend.services.ingestion.base import BaseJobSource, NormalizedJob
from backend.services.ingestion.remotive import detect_internship

logger = logging.getLogger(__name__)


class HimalayasSource(BaseJobSource):
    """Live remote engineering, AI, and product listings from Himalayas.app."""

    source_name = "himalayas"
    API_URL = "https://himalayas.app/jobs/api"

    async def fetch_jobs(self, limit: int = 50) -> List[NormalizedJob]:
        jobs: List[NormalizedJob] = []
        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=True,
                headers={"User-Agent": "InternScrap/1.0 (+https://internscrap.local)"},
            ) as client:
                resp = await client.get(self.API_URL, params={"limit": min(limit, 50)})
                if resp.status_code != 200:
                    logger.error(f"Himalayas API returned status {resp.status_code}")
                    return jobs

                data = resp.json()
                raw_jobs = data.get("jobs", [])[:limit]

                for item in raw_jobs:
                    if not isinstance(item, dict):
                        continue
                    title = (item.get("title") or "").strip()
                    company = (item.get("companyName") or "").strip()
                    if not title or not company:
                        continue

                    restrictions = [
                        str(loc).strip()
                        for loc in (item.get("locationRestrictions") or [])
                        if str(loc).strip()
                    ]
                    location = (
                        f"Remote ({', '.join(restrictions[:3])})"
                        if restrictions
                        else "Worldwide (Remote)"
                    )

                    categories = [
                        str(c).strip()
                        for c in (item.get("categories") or item.get("parentCategories") or [])
                        if str(c).strip()
                    ]
                    category = categories[0] if categories else "Software Development"

                    apply_url = (item.get("applicationLink") or item.get("guid") or "").strip()
                    description = (item.get("description") or item.get("excerpt") or "").strip()

                    min_sal = item.get("minSalary")
                    max_sal = item.get("maxSalary")
                    currency = (item.get("currency") or "USD").strip()
                    salary = None
                    if min_sal and max_sal:
                        salary = f"{currency} {int(min_sal):,} - {int(max_sal):,}"
                    elif min_sal:
                        salary = f"{currency} {int(min_sal):,}+"

                    posted_dt = datetime.now(timezone.utc)
                    pub_ts = item.get("pubDate")
                    if isinstance(pub_ts, (int, float)) and pub_ts > 0:
                        try:
                            posted_dt = datetime.fromtimestamp(pub_ts, timezone.utc)
                        except Exception:
                            posted_dt = datetime.now(timezone.utc)

                    seniority = [str(s) for s in (item.get("seniority") or [])]
                    is_intern = detect_internship(title, category, seniority + categories)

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
            logger.error(f"Error fetching from Himalayas: {e}")
        return jobs
