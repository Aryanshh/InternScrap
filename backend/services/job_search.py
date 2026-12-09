"""
Tokenized job search, synonym expansion, company matching, and geo-aware
Remote + Near-Me relevance ranking for the Listings feed.
"""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.services.ingestion.nearby_startups import haversine_km

TERM_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "ai": ("artificial intelligence", "llm", "genai", "generative ai", "machine learning", "ml"),
    "ml": ("machine learning", "deep learning", "ai", "pytorch", "tensorflow"),
    "genai": ("generative ai", "llm", "ai"),
    "llm": ("large language model", "ai", "genai"),
    "swe": ("software engineer", "software developer", "developer"),
    "sde": ("software development engineer", "software engineer", "developer"),
    "fullstack": ("full-stack", "full stack", "software engineer"),
    "full-stack": ("fullstack", "full stack"),
    "frontend": ("front-end", "front end", "react", "typescript"),
    "backend": ("back-end", "back end", "fastapi", "django", "node.js", "api"),
    "ds": ("data scientist", "data science", "analytics"),
    "data": ("data science", "data scientist", "data engineer", "analytics"),
    "uav": ("drone", "unmanned", "aerospace", "autonomous"),
    "drone": ("uav", "autonomous", "robotics", "aerial"),
    "robotics": ("robot", "autonomous", "ros", "embedded"),
    "intern": ("internship", "interns", "trainee", "fellowship", "fellow"),
    "internship": ("intern", "trainee", "fellowship"),
    "blr": ("bengaluru", "bangalore"),
    "bangalore": ("bengaluru", "blr"),
    "bengaluru": ("bangalore", "blr"),
    "del": ("delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida"),
    "delhi": ("new delhi", "ncr", "gurgaon", "gurugram", "noida"),
    "ncr": ("delhi", "new delhi", "gurgaon", "gurugram", "noida"),
    "gurgaon": ("gurugram", "ncr", "delhi"),
    "gurugram": ("gurgaon", "ncr", "delhi"),
    "bom": ("mumbai", "navi mumbai"),
    "mumbai": ("navi mumbai", "bom"),
    "hyd": ("hyderabad",),
    "sf": ("san francisco", "bay area"),
    "nyc": ("new york", "manhattan"),
}

CITY_COORDS: Dict[str, Tuple[float, float, str]] = {
    "bengaluru": (12.9716, 77.5946, "india"),
    "bangalore": (12.9716, 77.5946, "india"),
    "delhi": (28.6139, 77.2090, "india"),
    "new delhi": (28.6139, 77.2090, "india"),
    "gurugram": (28.4595, 77.0266, "india"),
    "gurgaon": (28.4595, 77.0266, "india"),
    "noida": (28.5355, 77.3910, "india"),
    "mumbai": (19.0760, 72.8777, "india"),
    "hyderabad": (17.3850, 78.4867, "india"),
    "pune": (18.5204, 73.8567, "india"),
    "chennai": (13.0827, 80.2707, "india"),
    "kolkata": (22.5726, 88.3639, "india"),
    "ahmedabad": (23.0225, 72.5714, "india"),
    "san francisco": (37.7749, -122.4194, "united states"),
    "austin": (30.2672, -97.7431, "united states"),
    "new york": (40.7128, -74.0060, "united states"),
    "seattle": (47.6062, -122.3321, "united states"),
    "boston": (42.3601, -71.0589, "united states"),
    "london": (51.5072, -0.1276, "united kingdom"),
    "berlin": (52.5200, 13.4050, "germany"),
    "munich": (48.1351, 11.5820, "germany"),
    "münchen": (48.1351, 11.5820, "germany"),
    "singapore": (1.3521, 103.8198, "singapore"),
    "toronto": (43.6532, -79.3832, "canada"),
    "dubai": (25.2048, 55.2708, "uae"),
}

COUNTRY_ALIASES: Dict[str, Tuple[str, ...]] = {
    "india": ("india", "bengaluru", "bangalore", "delhi", "mumbai", "hyderabad", "pune", "chennai", "noida", "gurugram", "gurgaon", "apac", "asia"),
    "united states": ("united states", "usa", "us only", "u.s.", "san francisco", "new york", "austin", "seattle", "boston", "north america"),
    "united kingdom": ("united kingdom", "uk", "london", "manchester", "europe", "emea"),
    "germany": ("germany", "deutschland", "berlin", "munich", "münchen", "hamburg", "aachen", "frankfurt", "europe", "dach"),
    "canada": ("canada", "toronto", "vancouver", "montreal", "north america"),
    "singapore": ("singapore", "apac", "asia"),
}

HIGH_SIGNAL_REMOTE_SOURCES = {
    "himalayas",
    "jobicy",
    "weworkremotely",
    "remotive",
    "remoteok",
    "outlier",
    "mercor",
    "alignerr",
    "mindrift",
    "wellfound",
}

FOREIGN_ON_SITE_MARKERS = (
    "deutschland",
    "germany",
    "berlin",
    "münchen",
    "munich",
    "aachen",
    "frankfurt",
    "hamburg",
    "köln",
    "guben",
    "(m/w/d)",
    "(w/m/d)",
    "(d/f/m)",
    "(f/m/d)",
    "(all genders)",
)


def _strip_html(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def parse_search_query(raw_query: Optional[str]) -> Dict[str, Any]:
    """Splits a user query into required phrases, positive tokens, and excluded -tokens."""
    raw = (raw_query or "").strip()
    if not raw:
        return {"phrases": [], "tokens": [], "negatives": []}

    phrases = [p.strip().lower() for p in re.findall(r'"([^"]+)"', raw) if p.strip()]
    remainder = re.sub(r'"[^"]+"', " ", raw)

    tokens: List[str] = []
    negatives: List[str] = []
    for part in re.split(r"[\s,;]+", remainder):
        clean = part.strip().lower()
        if not clean:
            continue
        if clean.startswith("-") and len(clean) > 1:
            negatives.append(clean[1:])
        else:
            tokens.append(clean)

    return {"phrases": phrases, "tokens": tokens, "negatives": negatives}


def _token_variants(token: str) -> List[str]:
    variants = [token]
    for syn in TERM_SYNONYMS.get(token, ()):
        if syn not in variants:
            variants.append(syn)
    return variants


def _contains_term(haystack_lower: str, term: str) -> bool:
    if not haystack_lower or not term:
        return False
    if len(term) <= 3 and term.isalnum():
        return bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", haystack_lower))
    return term in haystack_lower


def matches_company_filter(job_company: str, company_query: Optional[str]) -> Tuple[bool, float]:
    """Matches dedicated company filter with exact/prefix/token boosts."""
    q = (company_query or "").strip().lower()
    if not q:
        return True, 0.0

    comp_lower = (job_company or "").strip().lower()
    if not comp_lower:
        return False, 0.0

    if comp_lower == q:
        return True, 60.0
    if comp_lower.startswith(q):
        return True, 45.0
    if q in comp_lower:
        return True, 35.0

    parts = [p for p in re.split(r"[\s,&.-]+", q) if len(p) >= 2]
    if parts and all(p in comp_lower for p in parts):
        return True, 25.0

    return False, 0.0


def score_job_search(job_dict: Dict[str, Any], parsed_query: Dict[str, Any]) -> Tuple[bool, float]:
    """
    Computes multi-field relevance score for a job against a parsed search query.
    Returns (matches_query, relevance_score).
    """
    phrases: List[str] = parsed_query.get("phrases") or []
    tokens: List[str] = parsed_query.get("tokens") or []
    negatives: List[str] = parsed_query.get("negatives") or []

    if not phrases and not tokens and not negatives:
        return True, 0.0

    title = (job_dict.get("title") or "").lower()
    company = (job_dict.get("company") or "").lower()
    location = (job_dict.get("location") or "").lower()
    category = (job_dict.get("category") or "").lower()
    remote_type = (job_dict.get("remote_type") or "").lower()
    sources = " ".join(str(s).lower() for s in (job_dict.get("sources") or [job_dict.get("primary_source") or ""]))
    desc = _strip_html(job_dict.get("description") or "")[:4000].lower()

    full_text = f"{title} {company} {location} {category} {remote_type} {sources} {desc}"

    for neg in negatives:
        if _contains_term(f"{title} {company} {category} {location}", neg):
            return False, -100.0

    score = 0.0
    for phrase in phrases:
        if phrase not in full_text:
            return False, -100.0
        if phrase in title:
            score += 60.0
        elif phrase in company:
            score += 50.0
        elif phrase in location:
            score += 35.0
        else:
            score += 20.0

    if not tokens:
        return True, score

    core_matched_count = 0
    for tok in tokens:
        variants = _token_variants(tok)
        best_tok_score = 0.0
        matched_in_core = False

        for idx, var in enumerate(variants):
            factor = 1.0 if idx == 0 else 0.72
            var_score = 0.0

            if _contains_term(title, var):
                var_score += 38.0 * factor
                if title.startswith(var):
                    var_score += 8.0 * factor
                matched_in_core = True
            if _contains_term(company, var):
                var_score += 34.0 * factor
                if company.startswith(var):
                    var_score += 10.0 * factor
                matched_in_core = True
            if _contains_term(location, var) or _contains_term(remote_type, var):
                var_score += 24.0 * factor
                matched_in_core = True
            if _contains_term(category, var) or _contains_term(sources, var):
                var_score += 16.0 * factor
                matched_in_core = True
            if var_score == 0.0 and _contains_term(desc, var):
                var_score += 9.0 * factor

            if var_score > best_tok_score:
                best_tok_score = var_score

        if best_tok_score <= 0.0:
            return False, -100.0

        score += best_tok_score
        if matched_in_core:
            core_matched_count += 1

    if core_matched_count == len(tokens):
        score += 24.0

    return True, round(score, 2)


def _infer_country_from_text(text_lower: str) -> str:
    for country, aliases in COUNTRY_ALIASES.items():
        if any(alias in text_lower for alias in aliases):
            return country
    return ""


def _resolve_job_coordinates(
    job_dict: Dict[str, Any],
    startup_coords: Dict[str, Tuple[float, float]],
) -> Optional[Tuple[float, float]]:
    comp_key = (job_dict.get("company") or "").strip().lower()
    if comp_key in startup_coords:
        return startup_coords[comp_key]

    loc_lower = (job_dict.get("location") or "").lower()
    for city_key, (lat, lon, _country) in CITY_COORDS.items():
        if city_key in loc_lower:
            return (lat, lon)
    return None


def evaluate_geo_and_quality(
    job_dict: Dict[str, Any],
    *,
    near: Optional[str] = None,
    user_lat: Optional[float] = None,
    user_lon: Optional[float] = None,
    radius_km: float = 50.0,
    startup_coords: Optional[Dict[str, Tuple[float, float]]] = None,
) -> Dict[str, Any]:
    """
    Calculates proximity (`distance_km`), human-readable `location_match`,
    and `quality_score` prioritizing local jobs near the user and truly accessible remote jobs.
    """
    startup_coords = startup_coords or {}
    loc = (job_dict.get("location") or "").strip()
    loc_lower = loc.lower()
    title_lower = (job_dict.get("title") or "").lower()
    remote_type = (job_dict.get("remote_type") or "on-site").lower()
    source_lower = (job_dict.get("primary_source") or "").lower()

    near_clean = (near or "").strip().lower()
    near_tokens = [t for t in re.split(r"[\s,/-]+", near_clean) if len(t) >= 2 and t != "remote"]
    expanded_near_tokens: List[str] = []
    for t in near_tokens:
        for var in _token_variants(t):
            if var not in expanded_near_tokens:
                expanded_near_tokens.append(var)

    user_country = _infer_country_from_text(near_clean)
    if not user_country and user_lat is not None and user_lon is not None:
        # Rough India bounding check when GPS is present without city string
        if 6.0 <= user_lat <= 37.5 and 68.0 <= user_lon <= 97.5:
            user_country = "india"
        elif 24.0 <= user_lat <= 50.0 and -125.0 <= user_lon <= -66.0:
            user_country = "united states"

    # Compute exact distance if user GPS or recognized city coords exist
    ref_lat, ref_lon = user_lat, user_lon
    if (ref_lat is None or ref_lon is None) and near_clean:
        for city_key, (clat, clon, _c) in CITY_COORDS.items():
            if city_key in near_clean or any(tok == city_key for tok in expanded_near_tokens):
                ref_lat, ref_lon = clat, clon
                if not user_country:
                    user_country = _c
                break

    distance_km: Optional[float] = None
    job_coords = _resolve_job_coordinates(job_dict, startup_coords)
    if ref_lat is not None and ref_lon is not None and job_coords is not None:
        distance_km = round(haversine_km(ref_lat, ref_lon, job_coords[0], job_coords[1]), 1)

    is_worldwide_remote = remote_type == "remote" and (
        any(tok in loc_lower for tok in ("worldwide", "anywhere", "global", "remote / online"))
        or loc_lower in {"remote", "", "unknown", "flexible / various"}
    )

    city_text_match = bool(
        expanded_near_tokens
        and any(_contains_term(loc_lower, tok) for tok in expanded_near_tokens)
    )
    country_aliases = COUNTRY_ALIASES.get(user_country, ()) if user_country else ()
    country_match = bool(country_aliases and any(alias in loc_lower for alias in country_aliases))

    location_match: Optional[str] = None
    geo_score = 0.0

    if distance_km is not None and distance_km <= radius_km:
        location_match = f"Near You ({distance_km:.0f} km)" if distance_km >= 1 else "Near You (<1 km)"
        geo_score += 95.0 - min(distance_km, radius_km) * 0.4
    elif source_lower == "nearby_local" or city_text_match:
        location_match = "Local Match"
        geo_score += 82.0
    elif remote_type == "remote" and country_match:
        location_match = "Regional Remote"
        geo_score += 70.0
    elif is_worldwide_remote:
        location_match = "Worldwide Remote"
        geo_score += 56.0
    elif country_match:
        location_match = "In Your Country"
        geo_score += 48.0
    elif remote_type == "remote":
        location_match = "Remote"
        geo_score += 24.0
    elif remote_type == "hybrid":
        geo_score += 8.0

    # Downrank unrelated foreign on-site listings so relevant remote & local roles rise to page 1
    if location_match is None and remote_type != "remote":
        is_foreign_clutter = any(marker in loc_lower or marker in title_lower for marker in FOREIGN_ON_SITE_MARKERS)
        if is_foreign_clutter and not country_match and not city_text_match:
            geo_score -= 48.0
        elif source_lower == "arbeitnow":
            geo_score -= 30.0

    # Remote board & quality signals
    if source_lower in HIGH_SIGNAL_REMOTE_SOURCES:
        geo_score += 14.0
    elif source_lower == "nearby_local":
        geo_score += 18.0

    if job_dict.get("salary_range"):
        geo_score += 8.0

    has_url = bool(job_dict.get("apply_urls"))
    if has_url and not job_dict.get("is_stale_link"):
        geo_score += 10.0
    else:
        geo_score -= 18.0

    comp_str = (job_dict.get("company") or "").strip()
    if comp_str and not comp_str.startswith("@"):
        geo_score += 6.0

    # Freshness bonus
    posted_raw = job_dict.get("posted_date")
    if posted_raw:
        try:
            posted_dt = (
                posted_raw
                if isinstance(posted_raw, datetime)
                else datetime.fromisoformat(str(posted_raw).replace("Z", "+00:00"))
            )
            if posted_dt.tzinfo is None:
                posted_dt = posted_dt.replace(tzinfo=timezone.utc)
            age_days = max(0.0, (datetime.now(timezone.utc) - posted_dt).total_seconds() / 86400.0)
            if age_days <= 3:
                geo_score += 18.0
            elif age_days <= 10:
                geo_score += 12.0
            elif age_days <= 30:
                geo_score += 5.0
        except Exception:
            pass

    near_me_eligible = location_match in {
        "Local Match",
        "Regional Remote",
        "Worldwide Remote",
        "In Your Country",
    } or (location_match or "").startswith("Near You") or source_lower == "nearby_local"

    return {
        "distance_km": distance_km,
        "location_match": location_match,
        "geo_quality_score": round(geo_score, 2),
        "near_me_eligible": near_me_eligible,
    }
