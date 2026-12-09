import html
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List

import httpx
from dateutil import parser as date_parser

from backend.services.ingestion.base import BaseJobSource, NormalizedJob
from backend.services.ingestion.remotive import detect_internship

logger = logging.getLogger(__name__)


class WeWorkRemotelySource(BaseJobSource):
    """Live verified remote programming jobs from WeWorkRemotely RSS."""

    source_name = "weworkremotely"
    RSS_URL = "https://weworkremotely.com/categories/remote-programming-jobs.rss"

    async def fetch_jobs(self, limit: int = 40) -> List[NormalizedJob]:
        jobs: List[NormalizedJob] = []
        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=True,
                headers={"User-Agent": "InternScrap/1.0 (+https://internscrap.local)"},
            ) as client:
                resp = await client.get(self.RSS_URL)
                if resp.status_code != 200:
                    logger.error(f"WeWorkRemotely RSS returned status {resp.status_code}")
                    return jobs

                root = ET.fromstring(resp.text)
                items = root.findall("./channel/item")[:limit]

                for item in items:
                    raw_title = html.unescape((item.findtext("title") or "").strip())
                    if not raw_title:
                        continue

                    if ":" in raw_title:
                        company, title = [part.strip() for part in raw_title.split(":", 1)]
                    else:
                        company = "WeWorkRemotely Partner"
                        title = raw_title

                    if not title or not company:
                        continue

                    link = (item.findtext("link") or "").strip()
                    description = html.unescape((item.findtext("description") or "").strip())
                    region = html.unescape((item.findtext("region") or "").strip())
                    category = html.unescape((item.findtext("category") or "Engineering").strip())
                    location = f"Remote ({region})" if region else "Worldwide (Remote)"

                    posted_dt = datetime.now(timezone.utc)
                    pub_date = item.findtext("pubDate")
                    if pub_date:
                        try:
                            posted_dt = date_parser.parse(pub_date)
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
                            category=category or "Engineering",
                            is_internship=detect_internship(title, category),
                            description=description,
                            apply_urls=[link] if link else [],
                            sources=[self.source_name],
                            primary_source=self.source_name,
                            posted_date=posted_dt,
                            salary_range=None,
                        )
                    )
        except Exception as e:
            logger.error(f"Error fetching from WeWorkRemotely: {e}")
        return jobs
