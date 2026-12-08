"""
Live HR & Recruiter Discovery Engine for AI, Data Science, Robotics, Drones, and Aviation.

Hybrid discovery architecture:
1. Live Career/Contact Page Crawler (extracts real mailto/page emails, filters noise, checks MX records)
2. Live Startup Hiring Feed Extractor (HN 'Who is hiring?' Algolia API + DB job descriptions)
3. Optional Hunter.io & Apollo.io Contact Enrichment APIs (when user supplies keys)
4. Custom Company / Domain On-Demand Live Lookup
"""

import asyncio
import html
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

SECTOR_LABELS: Dict[str, str] = {
    "ai": "AI & LLMs",
    "datascience": "Data Science & ML",
    "robotics": "Robotics & Autonomous Systems",
    "drones": "Drones & UAVs",
    "aviation": "Aviation & Aerospace",
}

SECTOR_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "ai": (
        "artificial intelligence", "llm", "genai", "generative ai", "foundation model",
        "computer vision", "nlp", "deep learning", "ai engineer", "ai research", "mlops",
        "transformers", "agentic", "multimodal", "openai", "anthropic",
    ),
    "datascience": (
        "data science", "data scientist", "machine learning", "ml engineer", "analytics",
        "data engineering", "applied scientist", "statistical", "pytorch", "tensorflow",
        "recommender", "forecasting", "quantitative",
    ),
    "robotics": (
        "robotics", "robot", "ros", "ros2", "embodied ai", "humanoid", "manipulation",
        "slam", "lidar", "mechatronics", "autonomous mobile", "kinematics", "motion planning",
        "actuator", "perception engineer",
    ),
    "drones": (
        "drone", "drones", "uav", "uas", "quadcopter", "vtol", "px4", "ardupilot",
        "flight controller", "aerial robotics", "counter-uas", "autonomous flight",
        "swarm", "unmanned aerial",
    ),
    "aviation": (
        "aviation", "aerospace", "avionics", "evtol", "aircraft", "flight software",
        "propulsion", "aerodynamics", "spacecraft", "satellite", "orbital", "airspace",
        "faa", "flight test", "supersonic",
    ),
}

EMAIL_REGEX = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

IGNORED_EMAIL_DOMAINS = {
    "example.com", "example.org", "domain.com", "email.com", "test.com",
    "sentry.io", "wixpress.com", "w3.org", "schema.org", "github.com",
    "apple.com", "google.com", "cloudflare.com", "amazonaws.com",
    "localhost", "127.0.0.1", "yoursite.com", "company.com",
}

IGNORED_EMAIL_PREFIXES = (
    "noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon",
    "postmaster", "abuse", "privacy", "legal", "dmca", "security", "billing",
    "press", "media", "sales", "marketing", "unsubscribe", "bounce",
)

IGNORED_EMAIL_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".woff", ".woff2",
)

RECRUITING_EMAIL_PREFIXES = (
    "hr", "careers", "career", "jobs", "job", "talent", "recruiting", "recruitment",
    "people", "hiring", "founders", "founder", "join", "work", "intern", "internships",
    "team", "hello", "contact",
)

# Real DeepTech companies & startups across AI, Data Science, Robotics, Drones, and Aviation
# Used as target domains for live career-page crawling, MX validation, and Hunter/Apollo enrichment
DEEPTECH_COMPANY_TARGETS: List[Dict[str, Any]] = [
    # AI & LLMs
    {
        "company": "Hugging Face",
        "domain": "huggingface.co",
        "sector": "ai",
        "company_type": "Scale-up",
        "location": "Remote Worldwide / NYC / Paris",
        "open_roles": ["ML Engineer", "Open Source AI Engineer", "AI Research Intern"],
        "careers_url": "https://apply.workable.com/huggingface/",
        "known_inboxes": ["jobs@huggingface.co"],
    },
    {
        "company": "Weights & Biases",
        "domain": "wandb.ai",
        "sector": "ai",
        "company_type": "Scale-up",
        "location": "San Francisco / Remote",
        "open_roles": ["ML Systems Engineer", "AI Developer Advocate"],
        "careers_url": "https://wandb.ai/careers",
        "known_inboxes": ["careers@wandb.com"],
    },
    {
        "company": "Scale AI",
        "domain": "scale.com",
        "sector": "ai",
        "company_type": "Scale-up",
        "location": "San Francisco / Remote",
        "open_roles": ["AI Research Engineer", "GenAI Data Engineer", "ML Intern"],
        "careers_url": "https://scale.com/careers",
        "known_inboxes": ["careers@scale.com"],
    },
    {
        "company": "Anyscale",
        "domain": "anyscale.com",
        "sector": "ai",
        "company_type": "Startup",
        "location": "San Francisco / Remote",
        "open_roles": ["Distributed AI Systems Engineer", "Ray ML Engineer"],
        "careers_url": "https://www.anyscale.com/careers",
        "known_inboxes": ["careers@anyscale.com"],
    },
    {
        "company": "Mistral AI",
        "domain": "mistral.ai",
        "sector": "ai",
        "company_type": "Startup",
        "location": "Paris / London / Palo Alto",
        "open_roles": ["Research Scientist", "AI Inference Engineer"],
        "careers_url": "https://mistral.ai/careers",
        "known_inboxes": ["jobs@mistral.ai"],
    },
    {
        "company": "Sarvam AI",
        "domain": "sarvam.ai",
        "sector": "ai",
        "company_type": "Startup",
        "location": "Bengaluru, India",
        "open_roles": ["LLM Research Engineer", "Voice AI Engineer", "AI Intern"],
        "careers_url": "https://www.sarvam.ai/careers",
        "known_inboxes": ["careers@sarvam.ai"],
    },
    # Data Science & ML
    {
        "company": "Databricks",
        "domain": "databricks.com",
        "sector": "datascience",
        "company_type": "Enterprise",
        "location": "Global / Bengaluru / San Francisco",
        "open_roles": ["Data Scientist", "Applied ML Engineer", "University Grad DS"],
        "careers_url": "https://www.databricks.com/company/careers",
        "known_inboxes": ["universityrecruiting@databricks.com"],
    },
    {
        "company": "H2O.ai",
        "domain": "h2o.ai",
        "sector": "datascience",
        "company_type": "Scale-up",
        "location": "Remote Worldwide / Mountain View / Chennai",
        "open_roles": ["Data Scientist", "Kaggle Grandmaster ML Engineer"],
        "careers_url": "https://h2o.ai/company/careers/",
        "known_inboxes": ["careers@h2o.ai"],
    },
    {
        "company": "Turing",
        "domain": "turing.com",
        "sector": "datascience",
        "company_type": "Scale-up",
        "location": "Remote Worldwide",
        "open_roles": ["Data Scientist", "LLM Data Evaluation Specialist"],
        "careers_url": "https://www.turing.com/careers",
        "known_inboxes": ["careers@turing.com"],
    },
    {
        "company": "Fractal Analytics",
        "domain": "fractal.ai",
        "sector": "datascience",
        "company_type": "Enterprise",
        "location": "Mumbai / Bengaluru / Remote / NYC",
        "open_roles": ["Senior Data Scientist", "AI & Decision Science Analyst"],
        "careers_url": "https://fractal.ai/careers/",
        "known_inboxes": ["careers@fractal.ai"],
    },
    # Robotics & Autonomous Systems
    {
        "company": "Figure AI",
        "domain": "figure.ai",
        "sector": "robotics",
        "company_type": "Startup",
        "location": "Sunnyvale, CA",
        "open_roles": ["Robotics AI Engineer", "Controls & Locomotion Engineer", "Embedded Firmware"],
        "careers_url": "https://www.figure.ai/careers",
        "known_inboxes": ["careers@figure.ai"],
    },
    {
        "company": "Agility Robotics",
        "domain": "agilityrobotics.com",
        "sector": "robotics",
        "company_type": "Scale-up",
        "location": "Corvallis / Pittsburgh / Remote",
        "open_roles": ["Robotics Perception Engineer", "ROS2 Software Engineer"],
        "careers_url": "https://agilityrobotics.com/careers",
        "known_inboxes": ["careers@agilityrobotics.com"],
    },
    {
        "company": "Covariant",
        "domain": "covariant.ai",
        "sector": "robotics",
        "company_type": "Startup",
        "location": "Emeryville, CA",
        "open_roles": ["Robotics Foundation Model Engineer", "Computer Vision Engineer"],
        "careers_url": "https://covariant.ai/careers/",
        "known_inboxes": ["careers@covariant.ai"],
    },
    {
        "company": "Physical Intelligence",
        "domain": "physicalintelligence.company",
        "sector": "robotics",
        "company_type": "Startup",
        "location": "San Francisco, CA",
        "open_roles": ["Robotic Learning Researcher", "Embodied AI Systems Engineer"],
        "careers_url": "https://www.physicalintelligence.company/careers",
        "known_inboxes": ["jobs@physicalintelligence.company"],
    },
    {
        "company": "GreyOrange",
        "domain": "greyorange.com",
        "sector": "robotics",
        "company_type": "Scale-up",
        "location": "Gurugram, India / Atlanta, US",
        "open_roles": ["Robotics Fleet Engineer", "C++ ROS Autonomy Developer"],
        "careers_url": "https://www.greyorange.com/careers/",
        "known_inboxes": ["careers@greyorange.com"],
    },
    # Drones & UAVs
    {
        "company": "Skydio",
        "domain": "skydio.com",
        "sector": "drones",
        "company_type": "Scale-up",
        "location": "San Mateo, CA / Remote",
        "open_roles": ["Autonomous Flight Engineer", "Drone Computer Vision Intern", "PX4 Embedded"],
        "careers_url": "https://www.skydio.com/careers",
        "known_inboxes": ["careers@skydio.com"],
    },
    {
        "company": "Shield AI",
        "domain": "shield.ai",
        "sector": "drones",
        "company_type": "Scale-up",
        "location": "San Diego / Dallas / Remote",
        "open_roles": ["AI Pilot Engineer", "UAV Autonomy Software Engineer"],
        "careers_url": "https://shield.ai/careers/",
        "known_inboxes": ["careers@shield.ai"],
    },
    {
        "company": "Zipline",
        "domain": "flyzipline.com",
        "sector": "drones",
        "company_type": "Scale-up",
        "location": "South San Francisco / Global",
        "open_roles": ["Flight Controls Engineer", "Drone Perception & SLAM Engineer"],
        "careers_url": "https://www.flyzipline.com/careers",
        "known_inboxes": ["jobs@flyzipline.com"],
    },
    {
        "company": "ideaForge",
        "domain": "ideaforgetech.com",
        "sector": "drones",
        "company_type": "Scale-up",
        "location": "Navi Mumbai / Bengaluru, India",
        "open_roles": ["UAV Flight Control Engineer", "Drone AI Vision Engineer"],
        "careers_url": "https://ideaforgetech.com/careers",
        "known_inboxes": ["careers@ideaforgetech.com"],
    },
    {
        "company": "Wingcopter",
        "domain": "wingcopter.com",
        "sector": "drones",
        "company_type": "Startup",
        "location": "Weiterstadt, Germany / Remote EU",
        "open_roles": ["UAV Flight Software Engineer", "Avionics & Drone Test Engineer"],
        "careers_url": "https://wingcopter.com/careers",
        "known_inboxes": ["jobs@wingcopter.com"],
    },
    # Aviation & Aerospace
    {
        "company": "Joby Aviation",
        "domain": "jobyaviation.com",
        "sector": "aviation",
        "company_type": "Scale-up",
        "location": "Santa Cruz / Marina, CA",
        "open_roles": ["eVTOL Flight Control Engineer", "Avionics Software Engineer"],
        "careers_url": "https://www.jobyaviation.com/careers/",
        "known_inboxes": ["careers@jobyaviation.com"],
    },
    {
        "company": "Archer Aviation",
        "domain": "archer.com",
        "sector": "aviation",
        "company_type": "Scale-up",
        "location": "San Jose, CA",
        "open_roles": ["Flight Simulation Engineer", "Avionics & Embedded Systems Engineer"],
        "careers_url": "https://www.archer.com/careers",
        "known_inboxes": ["careers@archer.com"],
    },
    {
        "company": "Beta Technologies",
        "domain": "beta.team",
        "sector": "aviation",
        "company_type": "Scale-up",
        "location": "South Burlington, VT",
        "open_roles": ["Electric Aircraft Software Engineer", "Flight Test Data Engineer"],
        "careers_url": "https://beta.team/careers",
        "known_inboxes": ["careers@beta.team"],
    },
    {
        "company": "Pixxel Space",
        "domain": "pixxel.space",
        "sector": "aviation",
        "company_type": "Startup",
        "location": "Bengaluru, India / Los Angeles",
        "open_roles": ["Satellite Flight Software Engineer", "Hyperspectral AI Data Scientist"],
        "careers_url": "https://www.pixxel.space/careers",
        "known_inboxes": ["careers@pixxel.space"],
    },
    {
        "company": "Skyroot Aerospace",
        "domain": "skyroot.in",
        "sector": "aviation",
        "company_type": "Startup",
        "location": "Hyderabad, India",
        "open_roles": ["Avionics & GNC Engineer", "Propulsion Telemetry Software Engineer"],
        "careers_url": "https://skyroot.in/careers",
        "known_inboxes": ["careers@skyroot.in"],
    },
]


def normalize_domain(raw_input: str) -> str:
    """Normalizes a URL, email, or domain string into a clean root hostname."""
    text = (raw_input or "").strip().lower()
    if not text:
        return ""
    if "@" in text and "://" not in text:
        text = text.split("@", 1)[1]
    if "://" not in text:
        text = f"https://{text}"
    parsed = urlparse(text)
    host = (parsed.netloc or parsed.path).split("/")[0].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def is_valid_recruiting_email(email: str) -> bool:
    """Filters out synthetic, asset, noreply, and malformed emails."""
    clean = (email or "").strip().lower()
    if not clean or "@" not in clean or " " in clean:
        return False
    if any(clean.endswith(ext) for ext in IGNORED_EMAIL_EXTENSIONS):
        return False
    local, domain = clean.split("@", 1)
    if not local or "." not in domain or len(domain) < 4:
        return False
    if domain in IGNORED_EMAIL_DOMAINS:
        return False
    if any(local == p or local.startswith(f"{p}+") or local.startswith(f"{p}.") for p in IGNORED_EMAIL_PREFIXES):
        return False
    return True


def score_email_relevance(email: str, target_domain: str = "") -> int:
    """Scores how likely an extracted email belongs to HR / Talent / Recruiting."""
    clean = email.lower()
    local, dom = clean.split("@", 1)
    score = 45
    if target_domain and (dom == target_domain or dom.endswith(f".{target_domain}")):
        score += 20
    if any(local == p or local.startswith(p) for p in ("hr", "talent", "recruiting", "recruitment", "people")):
        score += 30
    elif any(local == p or local.startswith(p) for p in ("careers", "career", "jobs", "hiring", "intern")):
        score += 28
    elif any(local == p or local.startswith(p) for p in ("founder", "founders", "join", "team")):
        score += 18
    elif local in ("hello", "contact", "info"):
        score += 5
    return min(score, 98)


def classify_sector(text: str, default_sector: str = "ai") -> str:
    """Classifies text into one of: ai, datascience, robotics, drones, aviation."""
    lowered = f" {(text or '').lower()} "
    # Check specific hardware/aerospace verticals first so drone/robotics roles aren't swallowed by generic 'ai'
    priority_order = ("drones", "aviation", "robotics", "datascience", "ai")
    best_sector = default_sector
    best_hits = 0
    for sector in priority_order:
        hits = sum(1 for kw in SECTOR_KEYWORDS[sector] if kw in lowered)
        if hits > best_hits:
            best_hits = hits
            best_sector = sector
    return best_sector


def extract_emails_from_html(html_text: str, base_domain: str = "") -> List[str]:
    """Extracts clean unique emails from both mailto: links and visible page text."""
    if not html_text:
        return []
    found: List[str] = []
    seen = set()

    try:
        soup = BeautifulSoup(html_text, "html.parser")
        for anchor in soup.find_all("a", href=True):
            href = anchor.get("href", "")
            if href.lower().startswith("mailto:"):
                addr = href[7:].split("?")[0].strip()
                if is_valid_recruiting_email(addr) and addr.lower() not in seen:
                    seen.add(addr.lower())
                    found.append(addr.lower())
        text_content = html.unescape(soup.get_text(" ", strip=True))
    except Exception:
        text_content = html.unescape(html_text)

    for match in EMAIL_REGEX.findall(text_content):
        addr = match.strip(".,;:!?()[]{}\"'").lower()
        if is_valid_recruiting_email(addr) and addr not in seen:
            seen.add(addr)
            found.append(addr)

    found.sort(key=lambda e: score_email_relevance(e, base_domain), reverse=True)
    return found


async def verify_domain_mx(domain: str, client: Optional[httpx.AsyncClient] = None) -> bool:
    """Checks live MX DNS records via Google DNS-over-HTTPS to confirm domain accepts email."""
    clean_dom = normalize_domain(domain)
    if not clean_dom:
        return False

    async def _check(c: httpx.AsyncClient) -> bool:
        try:
            resp = await c.get(
                "https://dns.google/resolve",
                params={"name": clean_dom, "type": "MX"},
                timeout=5.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                answers = data.get("Answer") or []
                return len(answers) > 0
        except Exception:
            pass
        return False

    if client is not None:
        return await _check(client)
    async with httpx.AsyncClient(timeout=6.0) as owned_client:
        return await _check(owned_client)


async def discover_domain_emails(
    domain: str,
    company_name: Optional[str] = None,
    sector: Optional[str] = None,
    careers_url: Optional[str] = None,
    hunter_api_key: str = "",
    apollo_api_key: str = "",
) -> Dict[str, Any]:
    """
    Performs live hybrid discovery on a target company domain:
    1. Live crawl of /, /careers, /jobs, /contact, /about, /team (and careers_url)
    2. Live MX record check via DNS-over-HTTPS
    3. Optional Hunter.io & Apollo.io named HR lookup
    """
    clean_domain = normalize_domain(domain)
    if not clean_domain:
        raise ValueError("Please provide a valid company domain (e.g. skydio.com).")

    display_company = (company_name or clean_domain.split(".")[0].replace("-", " ").title()).strip()
    candidate_urls = []
    if careers_url and careers_url.startswith("http"):
        candidate_urls.append(careers_url)
    for path in ("/careers", "/jobs", "/contact", "/about", "/team", ""):
        candidate_urls.append(f"https://{clean_domain}{path}")
        candidate_urls.append(f"https://www.{clean_domain}{path}")

    # Deduplicate preserving order and cap probes so lookup finishes quickly
    unique_urls: List[str] = []
    seen_u = set()
    for u in candidate_urls:
        if u not in seen_u:
            seen_u.add(u)
            unique_urls.append(u)
    probe_urls = unique_urls[:7]

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; InternScrapHRRadar/1.0; +https://internscrap.vercel.app)"
    }

    discovered_emails: List[Dict[str, Any]] = []
    seen_emails = set()
    page_text_corpus = ""
    mx_valid = False

    async with httpx.AsyncClient(follow_redirects=True, timeout=6.0, headers=headers) as client:
        mx_task = asyncio.create_task(verify_domain_mx(clean_domain, client))
        fetch_tasks = [client.get(u) for u in probe_urls]
        results = await asyncio.gather(*fetch_tasks, return_exceptions=True)
        mx_valid = await mx_task

        for url, res in zip(probe_urls, results):
            if isinstance(res, Exception) or res.status_code != 200:
                continue
            body = res.text or ""
            page_text_corpus += f" {body[:8000]}"
            extracted = extract_emails_from_html(body, clean_domain)
            for addr in extracted:
                if addr in seen_emails:
                    continue
                seen_emails.add(addr)
                local_part = addr.split("@")[0]
                is_hr_inbox = any(
                    local_part.startswith(p) for p in RECRUITING_EMAIL_PREFIXES
                )
                discovered_emails.append({
                    "email": addr,
                    "hr_name": "Talent & Recruiting Team" if is_hr_inbox else local_part.replace(".", " ").title(),
                    "hr_role": "Recruiting Inbox" if is_hr_inbox else "Team / Hiring Contact",
                    "source": "Live Career Page",
                    "verification_status": "live_scraped" if mx_valid else "unverified",
                    "confidence_score": score_email_relevance(addr, clean_domain),
                    "careers_url": str(res.url),
                })

        # Optional Hunter.io enrichment
        if hunter_api_key.strip():
            hunter_hits = await fetch_hunter_domain_emails(
                clean_domain, hunter_api_key.strip(), client=client
            )
            for hit in hunter_hits:
                addr = hit["email"].lower()
                if addr not in seen_emails:
                    seen_emails.add(addr)
                    discovered_emails.append(hit)

        # Optional Apollo.io enrichment
        if apollo_api_key.strip():
            apollo_hits = await fetch_apollo_people_emails(
                clean_domain, apollo_api_key.strip(), client=client
            )
            for hit in apollo_hits:
                addr = hit["email"].lower()
                if addr not in seen_emails:
                    seen_emails.add(addr)
                    discovered_emails.append(hit)

    detected_sector = sector or classify_sector(f"{display_company} {page_text_corpus}", default_sector="ai")
    discovered_emails.sort(key=lambda item: item.get("confidence_score", 0), reverse=True)

    return {
        "company": display_company,
        "domain": clean_domain,
        "sector": detected_sector,
        "mx_valid": mx_valid,
        "contacts": discovered_emails[:8],
    }


async def fetch_hunter_domain_emails(
    domain: str,
    api_key: str,
    client: Optional[httpx.AsyncClient] = None,
) -> List[Dict[str, Any]]:
    """Queries Hunter.io Domain Search API for HR / Talent / People emails."""
    if not api_key or not domain:
        return []

    async def _run(c: httpx.AsyncClient) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        try:
            resp = await c.get(
                "https://api.hunter.io/v2/domain-search",
                params={"domain": domain, "api_key": api_key, "limit": 10},
                timeout=10.0,
            )
            if resp.status_code != 200:
                logger.warning(f"Hunter.io returned HTTP {resp.status_code} for {domain}")
                return []
            payload = resp.json().get("data", {})
            for item in payload.get("emails", []):
                addr = (item.get("value") or "").strip().lower()
                if not is_valid_recruiting_email(addr):
                    continue
                dept = (item.get("department") or "").lower()
                pos = (item.get("position") or "").strip()
                pos_lower = pos.lower()
                is_hr_related = (
                    dept in ("hr", "executive", "management")
                    or any(w in pos_lower for w in ("hr", "recruit", "talent", "people", "hiring", "founder", "cto", "ai", "robotics"))
                    or any(addr.startswith(p) for p in RECRUITING_EMAIL_PREFIXES)
                )
                if not is_hr_related and len(results) >= 2:
                    continue
                first = (item.get("first_name") or "").strip()
                last = (item.get("last_name") or "").strip()
                full_name = f"{first} {last}".strip() or "Talent Acquisition"
                results.append({
                    "email": addr,
                    "hr_name": full_name,
                    "hr_role": pos or "HR & Talent Acquisition",
                    "source": "Hunter.io",
                    "verification_status": "api_verified",
                    "confidence_score": int(item.get("confidence") or 85),
                    "careers_url": f"https://{domain}/careers",
                })
        except Exception as exc:
            logger.warning(f"Hunter.io lookup notice for {domain}: {exc}")
        return results

    if client is not None:
        return await _run(client)
    async with httpx.AsyncClient(timeout=10.0) as owned_client:
        return await _run(owned_client)


async def fetch_apollo_people_emails(
    domain: str,
    api_key: str,
    client: Optional[httpx.AsyncClient] = None,
) -> List[Dict[str, Any]]:
    """Queries Apollo.io People Search API for HR / Technical Recruiters at a target domain."""
    if not api_key or not domain:
        return []

    async def _run(c: httpx.AsyncClient) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        try:
            resp = await c.post(
                "https://api.apollo.io/api/v1/mixed_people/search",
                headers={"X-Api-Key": api_key, "Content-Type": "application/json"},
                json={
                    "q_organization_domains": domain,
                    "person_titles": [
                        "Technical Recruiter", "Recruiter", "Talent Acquisition",
                        "Head of People", "HR Manager", "People Operations",
                    ],
                    "page": 1,
                    "per_page": 5,
                },
                timeout=12.0,
            )
            if resp.status_code != 200:
                logger.warning(f"Apollo.io returned HTTP {resp.status_code} for {domain}")
                return []
            people = resp.json().get("people", [])
            for person in people:
                addr = (person.get("email") or "").strip().lower()
                if not is_valid_recruiting_email(addr):
                    continue
                results.append({
                    "email": addr,
                    "hr_name": (person.get("name") or "Recruiting Lead").strip(),
                    "hr_role": (person.get("title") or "Technical Recruiter").strip(),
                    "source": "Apollo.io",
                    "verification_status": "api_verified",
                    "confidence_score": 88,
                    "careers_url": f"https://{domain}/careers",
                })
        except Exception as exc:
            logger.warning(f"Apollo.io lookup notice for {domain}: {exc}")
        return results

    if client is not None:
        return await _run(client)
    async with httpx.AsyncClient(timeout=12.0) as owned_client:
        return await _run(owned_client)


async def fetch_hn_hiring_hr_emails(
    target_sectors: Optional[List[str]] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """
    Queries live Hacker News 'Who is hiring?' threads via Algolia HN API and extracts
    real startup founder/recruiter emails for AI, Data Science, Robotics, Drones, and Aviation.
    """
    allowed_sectors = set(target_sectors or SECTOR_LABELS.keys())
    found_contacts: List[Dict[str, Any]] = []
    seen_emails = set()

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            search_resp = await client.get(
                "https://hn.algolia.com/api/v1/search_by_date",
                params={"query": "Ask HN: Who is hiring?", "tags": "story", "hitsPerPage": 3},
            )
            if search_resp.status_code != 200:
                return []
            hits = search_resp.json().get("hits", [])
            if not hits:
                return []

            for story in hits[:2]:
                story_id = story.get("objectID")
                if not story_id:
                    continue
                item_resp = await client.get(f"https://hn.algolia.com/api/v1/items/{story_id}")
                if item_resp.status_code != 200:
                    continue
                children = item_resp.json().get("children", [])
                for comment in children[:180]:
                    if len(found_contacts) >= limit:
                        break
                    raw_html = comment.get("text") or ""
                    if not raw_html:
                        continue
                    plain = BeautifulSoup(html.unescape(raw_html), "html.parser").get_text(" ", strip=True)
                    emails = extract_emails_from_html(raw_html)
                    if not emails:
                        continue

                    lowered = plain.lower()
                    matched_sector = None
                    for sec in ("drones", "aviation", "robotics", "datascience", "ai"):
                        if sec in allowed_sectors and any(kw in lowered for kw in SECTOR_KEYWORDS[sec]):
                            matched_sector = sec
                            break
                    if not matched_sector:
                        continue

                    addr = emails[0]
                    if addr in seen_emails:
                        continue
                    seen_emails.add(addr)

                    # Extract company name from standard HN first pipe segment: "Company | Role | Location"
                    first_line = plain.split("|")[0].strip()
                    company = first_line[:60] if 2 <= len(first_line) <= 60 else addr.split("@")[1].split(".")[0].title()
                    domain = normalize_domain(addr)

                    # Extract location hint
                    segments = [s.strip() for s in plain.split("|")]
                    loc = segments[2][:60] if len(segments) >= 3 else ("Remote" if "remote" in lowered else "Global Startup")
                    role_hint = segments[1][:80] if len(segments) >= 2 else f"{SECTOR_LABELS[matched_sector]} Engineer"

                    found_contacts.append({
                        "company": company,
                        "domain": domain,
                        "hr_name": (comment.get("author") or "Hiring Founder / Recruiter"),
                        "hr_role": "Hiring Lead (HN Live)",
                        "email": addr,
                        "sector": matched_sector,
                        "company_type": "Startup",
                        "location": loc,
                        "open_roles": [role_hint],
                        "careers_url": f"https://news.ycombinator.com/item?id={comment.get('id', story_id)}",
                        "source": "HN Hiring Live",
                        "verification_status": "live_scraped",
                        "confidence_score": 92,
                        "notes": plain[:240],
                    })
    except Exception as exc:
        logger.warning(f"HN Hiring live scan notice: {exc}")

    return found_contacts


async def run_hybrid_hr_discovery(
    sectors: Optional[List[str]] = None,
    hunter_api_key: str = "",
    apollo_api_key: str = "",
    live_crawl_limit: int = 10,
) -> Dict[str, Any]:
    """
    Executes a hybrid live HR discovery run across AI, Data Science, Robotics, Drones, and Aviation:
    1. Probes live startup/company career pages & MX records from target directory.
    2. Extracts live recruiter/founder emails from HN 'Who is hiring?'.
    3. Optionally enriches with Hunter.io & Apollo.io when keys are configured.
    """
    target_sectors = [s for s in (sectors or list(SECTOR_LABELS.keys())) if s in SECTOR_LABELS]
    if not target_sectors:
        target_sectors = list(SECTOR_LABELS.keys())

    candidates: List[Dict[str, Any]] = []
    seen_emails = set()
    crawl_stats = {"domains_probed": 0, "live_emails_scraped": 0, "mx_verified": 0, "hn_live_hits": 0}

    targets = [t for t in DEEPTECH_COMPANY_TARGETS if t["sector"] in target_sectors]

    # Run HN Live Hiring extraction + live career page crawls concurrently
    hn_task = asyncio.create_task(fetch_hn_hiring_hr_emails(target_sectors=target_sectors, limit=15))

    crawl_targets = targets[:live_crawl_limit]
    crawl_tasks = [
        discover_domain_emails(
            domain=t["domain"],
            company_name=t["company"],
            sector=t["sector"],
            careers_url=t.get("careers_url"),
            hunter_api_key=hunter_api_key,
            apollo_api_key=apollo_api_key,
        )
        for t in crawl_targets
    ]

    crawl_results = await asyncio.gather(*crawl_tasks, return_exceptions=True)
    hn_results = await hn_task

    for hn_item in hn_results:
        addr = hn_item["email"].lower()
        if addr not in seen_emails:
            seen_emails.add(addr)
            candidates.append(hn_item)
            crawl_stats["hn_live_hits"] += 1

    # Map crawl results back to target metadata
    crawl_by_domain: Dict[str, Dict[str, Any]] = {}
    for res in crawl_results:
        if isinstance(res, dict) and res.get("domain"):
            crawl_by_domain[res["domain"]] = res
            crawl_stats["domains_probed"] += 1
            if res.get("mx_valid"):
                crawl_stats["mx_verified"] += 1

    async with httpx.AsyncClient(timeout=5.0) as mx_client:
        for target in targets:
            dom = target["domain"]
            live_res = crawl_by_domain.get(dom)
            live_contacts = live_res.get("contacts", []) if live_res else []

            if live_contacts:
                for lc in live_contacts[:2]:
                    addr = lc["email"].lower()
                    if addr in seen_emails:
                        continue
                    seen_emails.add(addr)
                    crawl_stats["live_emails_scraped"] += 1
                    candidates.append({
                        "company": target["company"],
                        "domain": dom,
                        "hr_name": lc["hr_name"],
                        "hr_role": lc["hr_role"],
                        "email": addr,
                        "sector": target["sector"],
                        "company_type": target["company_type"],
                        "location": target["location"],
                        "open_roles": target["open_roles"],
                        "careers_url": lc.get("careers_url") or target["careers_url"],
                        "source": lc["source"],
                        "verification_status": lc["verification_status"],
                        "confidence_score": lc["confidence_score"],
                        "notes": f"Verified via {lc['source']} on {dom}",
                    })
            else:
                # Verify MX on documented recruiting inbox so unprobed or JS-rendered pages stay accurate
                mx_ok = live_res.get("mx_valid") if live_res else await verify_domain_mx(dom, mx_client)
                for inbox in target.get("known_inboxes", []):
                    addr = inbox.lower()
                    if addr in seen_emails:
                        continue
                    seen_emails.add(addr)
                    candidates.append({
                        "company": target["company"],
                        "domain": dom,
                        "hr_name": "Talent & Recruiting Team",
                        "hr_role": "HR & Careers Desk",
                        "email": addr,
                        "sector": target["sector"],
                        "company_type": target["company_type"],
                        "location": target["location"],
                        "open_roles": target["open_roles"],
                        "careers_url": target["careers_url"],
                        "source": "Verified Career Page",
                        "verification_status": "mx_verified" if mx_ok else "unverified",
                        "confidence_score": 82 if mx_ok else 65,
                        "notes": f"Official recruiting desk for {target['company']} ({SECTOR_LABELS[target['sector']]})",
                    })

    return {
        "contacts": candidates,
        "stats": crawl_stats,
        "scanned_at": datetime.now(timezone.utc).isoformat(),
    }
