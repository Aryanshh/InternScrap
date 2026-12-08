import asyncio
import os
import sys
from email import message_from_string
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.database import Base, get_db
from backend.models.hr_contact import HRSettings
from backend.models.profile import UserProfile
from backend.models.resume import Resume
from backend.main import app
from backend.services.hr_outreach import generate_clean_pdf_resume
from backend.services.ingestion.nearby_startups import (
    discover_nearby_startups,
    extract_linkedin_from_html,
    extract_phone_numbers_from_html,
    haversine_km,
)


@pytest.fixture()
def isolated_client(tmp_path):
    db_file = tmp_path / "nearby_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    seed_db = TestingSessionLocal()
    seed_db.add(
        UserProfile(
            id="Aryanshh",
            full_name="Aryanshh Srivastava",
            email="aryanshh@example.com",
            headline="AI & Robotics Engineer",
            skills=["Python", "PyTorch", "ROS2", "Computer Vision"],
        )
    )
    pdf_bytes = generate_clean_pdf_resume({"full_name": "Aryanshh Srivastava", "skills": ["Python", "ROS2"]})
    seed_db.add(
        Resume(
            id="res_map_1",
            filename="Aryanshh_Map_Resume.pdf",
            raw_text="Aryanshh Srivastava AI Robotics Python",
            parsed_json={"skills": ["Python", "ROS2"]},
            file_data=pdf_bytes,
            content_type="application/pdf",
            is_active=True,
        )
    )
    seed_db.add(
        HRSettings(
            user_id="Aryanshh",
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_user="aryanshh@gmail.com",
            smtp_password="app_password_1234",
            sender_name="Aryanshh Srivastava",
            default_resume_source="uploaded",
        )
    )
    seed_db.commit()
    seed_db.close()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        test_engine.dispose()


def test_geo_distance_phone_and_linkedin_extractors():
    # Bengaluru to Koramangala ~4-5 km
    dist = haversine_km(12.9716, 77.5946, 12.9352, 77.6245)
    assert 4.0 <= dist <= 6.5

    html_sample = """
    <html><body>
      <a href="tel:+91 80 4123 6444">Call Us</a>
      <a href="https://www.linkedin.com/in/founder-name/">Founder</a>
      <a href="https://www.linkedin.com/company/aero-uav-labs/">Company</a>
    </body></html>
    """
    phones = extract_phone_numbers_from_html(html_sample)
    assert "+91 80 4123 6444" in phones

    li = extract_linkedin_from_html(html_sample)
    assert li == "https://www.linkedin.com/company/aero-uav-labs"


def test_live_overpass_discovery_and_website_enrichment_mocked():
    async def _run():
        mock_overpass_resp = MagicMock()
        mock_overpass_resp.status_code = 200
        mock_overpass_resp.json.return_value = {
            "elements": [
                {
                    "type": "node",
                    "id": 1001,
                    "lat": 12.975,
                    "lon": 77.605,
                    "tags": {
                        "name": "AeroDrone AI Systems",
                        "office": "it",
                        "website": "https://aerodrone.ai",
                        "addr:street": "MG Road",
                        "addr:city": "Bengaluru",
                    },
                }
            ]
        }

        mock_nom_resp = MagicMock()
        mock_nom_resp.status_code = 200
        mock_nom_resp.json.return_value = {
            "address": {"suburb": "Indiranagar", "city": "Bengaluru", "country": "India"}
        }

        mock_site_resp = MagicMock()
        mock_site_resp.status_code = 200
        mock_site_resp.text = """
        <html><body>
          <p>Contact HR at <a href="mailto:talent@aerodrone.ai">talent@aerodrone.ai</a></p>
          <a href="tel:+91 80 9988 7766">Phone</a>
          <a href="https://www.linkedin.com/company/aerodrone-ai/">LinkedIn</a>
        </body></html>
        """

        async def mock_post(url, **kwargs):
            return mock_overpass_resp

        async def mock_get(url, **kwargs):
            if "nominatim" in str(url):
                return mock_nom_resp
            return mock_site_resp

        with patch("backend.services.ingestion.nearby_startups.httpx.AsyncClient") as mock_cls:
            mc = AsyncMock()
            mc.post.side_effect = mock_post
            mc.get.side_effect = mock_get
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mc)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=None)

            res = await discover_nearby_startups(12.9716, 77.5946, radius_km=25.0)
            assert res["center"]["label"] == "Indiranagar, Bengaluru, India"
            assert res["osm_live_count"] >= 1

            aero = next(s for s in res["startups"] if s["name"] == "AeroDrone AI Systems")
            assert aero["email"] == "talent@aerodrone.ai"
            assert aero["phone"] == "+91 80 9988 7766"
            assert aero["linkedin_url"] == "https://www.linkedin.com/company/aerodrone-ai"

    asyncio.run(_run())


def test_nearby_discover_and_one_click_email_with_resume(isolated_client):
    mocked_discovery = {
        "center": {"latitude": 12.9716, "longitude": 77.5946, "label": "Indiranagar, Bengaluru, India"},
        "radius_km": 30.0,
        "count": 1,
        "osm_live_count": 1,
        "startups": [
            {
                "name": "Indiranagar Robotics Lab",
                "domain": "indirobotics.ai",
                "sector": "robotics",
                "latitude": 12.978,
                "longitude": 77.640,
                "address": "100ft Road, Indiranagar",
                "city": "Bengaluru",
                "phone": "+91 80 4455 6677",
                "email": "careers@indirobotics.ai",
                "linkedin_url": "https://www.linkedin.com/company/indirobotics/",
                "website_url": "https://indirobotics.ai",
                "hr_name": "Talent Team",
                "hr_role": "HR Desk",
                "open_roles": ["ROS2 Engineer"],
                "source": "OpenStreetMap Live",
                "verification_status": "live_scraped",
            }
        ],
    }

    with patch(
        "backend.routes.nearby_map.discover_nearby_startups",
        new=AsyncMock(return_value=mocked_discovery),
    ):
        disc = isolated_client.post(
            "/api/nearby/discover",
            headers={"X-User-Id": "Aryanshh"},
            json={"latitude": 12.9716, "longitude": 77.5946, "radius_km": 30.0, "sector": "all"},
        )
    assert disc.status_code == 200, disc.text
    disc_data = disc.json()
    assert disc_data["count"] == 1
    startup = disc_data["startups"][0]
    assert startup["phone"] == "+91 80 4455 6677"
    assert startup["email"] == "careers@indirobotics.ai"
    assert "linkedin.com/company/indirobotics" in startup["linkedin_url"]

    # Preview email
    prev = isolated_client.post(
        f"/api/nearby/startups/{startup['id']}/preview-email",
        headers={"X-User-Id": "Aryanshh"},
        json={},
    )
    assert prev.status_code == 200, prev.text
    assert prev.json()["resume_filename"] == "Aryanshh_Map_Resume.pdf"

    # Send email via mocked SMTP and assert attachment
    sent_messages = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=15):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            pass

        def starttls(self):
            pass

        def login(self, user, password):
            assert user == "aryanshh@gmail.com"

        def sendmail(self, sender, recipient, raw_msg):
            sent_messages.append((sender, recipient, raw_msg))

    with patch("backend.services.hr_outreach.smtplib.SMTP", FakeSMTP):
        send_res = isolated_client.post(
            f"/api/nearby/startups/{startup['id']}/send-email",
            headers={"X-User-Id": "Aryanshh"},
            json={},
        )
    assert send_res.status_code == 200, send_res.text
    assert send_res.json()["status"] == "sent"
    assert len(sent_messages) == 1
    parsed = message_from_string(sent_messages[0][2])
    attachments = [p.get_filename() for p in parsed.walk() if p.get_content_disposition() == "attachment"]
    assert "Aryanshh_Map_Resume.pdf" in attachments


def test_add_new_company_to_map_and_entity_filtering(isolated_client):
    mock_pin = {
        "name": "AeroNova Drones",
        "domain": "aeronova.ai",
        "sector": "drones",
        "entity_type": "new_company",
        "is_actively_hiring": True,
        "founded_year": "2025",
        "latitude": 12.9718,
        "longitude": 77.6411,
        "address": "Indiranagar, Bengaluru",
        "city": "Bengaluru",
        "phone": "+91 80 5555 9999",
        "email": "jobs@aeronova.ai",
        "linkedin_url": "https://www.linkedin.com/company/aeronova-ai",
        "website_url": "https://aeronova.ai",
        "hr_name": "Talent & Recruiting Team",
        "hr_role": "HR & Careers Desk",
        "open_roles": ["UAV Autonomy Intern"],
        "source": "Added to Map",
        "verification_status": "live_map",
    }

    with patch(
        "backend.routes.nearby_map.build_company_pin_from_input",
        new=AsyncMock(return_value=mock_pin),
    ):
        add_res = isolated_client.post(
            "/api/nearby/companies",
            headers={"X-User-Id": "Aryanshh"},
            json={
                "name": "AeroNova Drones",
                "address_or_city": "Indiranagar, Bengaluru",
                "website_url": "https://aeronova.ai",
                "sector": "drones",
                "entity_type": "new_company",
            },
        )
    assert add_res.status_code == 200, add_res.text
    created = add_res.json()["startup"]
    assert created["name"] == "AeroNova Drones"
    assert created["entity_type"] == "new_company"
    assert created["email"] == "jobs@aeronova.ai"
    assert created["phone"] == "+91 80 5555 9999"

    # Filter by entity_type=new_company
    list_res = isolated_client.get(
        "/api/nearby/startups?entity_type=new_company",
        headers={"X-User-Id": "Aryanshh"},
    )
    assert list_res.status_code == 200
    assert list_res.json()["count"] == 1
    assert list_res.json()["startups"][0]["name"] == "AeroNova Drones"

    # Filter by entity_type=hiring_company excludes nothing since is_actively_hiring=True
    hiring_res = isolated_client.get(
        "/api/nearby/startups?hiring_only=true",
        headers={"X-User-Id": "Aryanshh"},
    )
    assert hiring_res.status_code == 200
    assert hiring_res.json()["count"] == 1
