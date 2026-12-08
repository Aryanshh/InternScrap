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
from backend.main import app
from backend.models.profile import UserProfile
from backend.models.resume import Resume
from backend.services.hr_outreach import generate_clean_pdf_resume
from backend.services.ingestion.hr_finder import (
    classify_sector,
    discover_domain_emails,
    extract_emails_from_html,
    fetch_hunter_domain_emails,
    is_valid_recruiting_email,
    normalize_domain,
)


@pytest.fixture()
def isolated_client(tmp_path):
    """Provides a FastAPI TestClient backed by an isolated temporary SQLite DB."""
    db_file = tmp_path / "hr_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    # Seed candidate profile & binary resume for outreach attachment tests
    seed_db = TestingSessionLocal()
    seed_db.add(
        UserProfile(
            id="Aryanshh",
            full_name="Aryanshh Srivastava",
            email="aryanshh@example.com",
            headline="AI & Robotics Engineer",
            skills=["Python", "PyTorch", "ROS2", "Computer Vision"],
            personal_pitch="Built autonomous perception pipelines for UAVs and LLM systems.",
        )
    )
    pdf_bytes = generate_clean_pdf_resume({"full_name": "Aryanshh Srivastava", "skills": ["Python", "ROS2"]})
    seed_db.add(
        Resume(
            id="res_test_1",
            filename="Aryanshh_Robotics_Resume.pdf",
            raw_text="Aryanshh Srivastava AI Robotics Drones Python ROS2",
            parsed_json={"skills": ["Python", "ROS2", "PyTorch"]},
            file_data=pdf_bytes,
            content_type="application/pdf",
            is_active=True,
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


def test_email_extraction_filtering_and_sector_classification():
    assert normalize_domain("https://www.skydio.com/careers") == "skydio.com"
    assert normalize_domain("careers@shield.ai") == "shield.ai"

    assert is_valid_recruiting_email("talent@skydio.com") is True
    assert is_valid_recruiting_email("noreply@skydio.com") is False
    assert is_valid_recruiting_email("logo@2x.png") is False
    assert is_valid_recruiting_email("test@example.com") is False

    html_sample = """
    <html><body>
      <a href="mailto:careers@dronestartup.ai">Apply Now</a>
      <p>Reach our founder at founder@dronestartup.ai or skip noreply@dronestartup.ai</p>
      <img src="banner@2x.png" />
    </body></html>
    """
    extracted = extract_emails_from_html(html_sample, "dronestartup.ai")
    assert "careers@dronestartup.ai" in extracted
    assert "founder@dronestartup.ai" in extracted
    assert "noreply@dronestartup.ai" not in extracted
    assert all(not e.endswith(".png") for e in extracted)

    assert classify_sector("Autonomous UAV quadcopter flight controller PX4") == "drones"
    assert classify_sector("eVTOL aircraft avionics and flight test") == "aviation"
    assert classify_sector("Humanoid manipulation with ROS2 and LiDAR SLAM") == "robotics"
    assert classify_sector("Data Scientist forecasting & statistical analytics") == "datascience"
    assert classify_sector("LLM foundation model research engineer") == "ai"


def test_live_domain_crawler_and_hunter_mocked():
    async def _run():
        mock_html_resp = MagicMock()
        mock_html_resp.status_code = 200
        mock_html_resp.url = "https://aerorobotics.ai/careers"
        mock_html_resp.text = """
        <html><body>
          <h1>Careers in Drones & Robotics</h1>
          <p>Send your CV to <a href="mailto:talent@aerorobotics.ai">talent@aerorobotics.ai</a></p>
        </body></html>
        """

        mock_mx_resp = MagicMock()
        mock_mx_resp.status_code = 200
        mock_mx_resp.json.return_value = {"Answer": [{"data": "10 mx1.aerorobotics.ai."}]}

        mock_hunter_resp = MagicMock()
        mock_hunter_resp.status_code = 200
        mock_hunter_resp.json.return_value = {
            "data": {
                "emails": [
                    {
                        "value": "maya.hr@aerorobotics.ai",
                        "first_name": "Maya",
                        "last_name": "Rao",
                        "department": "hr",
                        "position": "Head of People",
                        "confidence": 94,
                    }
                ]
            }
        }

        async def mock_get(url, **kwargs):
            if "dns.google" in str(url):
                return mock_mx_resp
            if "api.hunter.io" in str(url):
                return mock_hunter_resp
            return mock_html_resp

        with patch("backend.services.ingestion.hr_finder.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get.side_effect = mock_get
            mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=None)

            res = await discover_domain_emails(
                "aerorobotics.ai",
                hunter_api_key="dummy_hunter_key_123",
            )
            assert res["mx_valid"] is True
            assert res["sector"] in ("drones", "robotics")
            emails = {c["email"] for c in res["contacts"]}
            assert "talent@aerorobotics.ai" in emails
            assert "maya.hr@aerorobotics.ai" in emails

    asyncio.run(_run())


def test_hr_contacts_settings_masking_and_one_click_smtp_with_pdf_attachment(isolated_client):
    # 1. Initial baseline seed & sector filtering
    res_all = isolated_client.get("/api/hr/contacts?sector=all", headers={"X-User-Id": "Aryanshh"})
    assert res_all.status_code == 200, res_all.text
    data_all = res_all.json()
    assert data_all["count"] >= 20
    for sec in ("ai", "datascience", "robotics", "drones", "aviation"):
        assert data_all["sector_counts"][sec] >= 3
    assert data_all["active_resume"]["has_binary"] is True

    # 2. Configure Gmail / SMTP & Hunter keys -> confirm secrets are masked
    upd = isolated_client.put(
        "/api/hr/settings",
        headers={"X-User-Id": "Aryanshh"},
        json={
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            "smtp_user": "aryanshh@gmail.com",
            "smtp_password": "abcd efgh ijkl mnop",
            "hunter_api_key": "secret_hunter_9999",
            "default_resume_source": "uploaded",
        },
    )
    assert upd.status_code == 200
    cfg = upd.json()["settings"]
    assert cfg["smtp_configured"] is True
    assert cfg["smtp_password_preview"] == "***mnop"
    assert cfg["hunter_key_preview"] == "***9999"
    assert "abcd efgh" not in str(cfg)
    assert "secret_hunter" not in str(cfg)

    # 3. Pick a Drones HR contact and preview rendered outreach email
    drones_res = isolated_client.get("/api/hr/contacts?sector=drones", headers={"X-User-Id": "Aryanshh"})
    assert drones_res.status_code == 200
    target_contact = drones_res.json()["contacts"][0]

    prev_res = isolated_client.post(
        "/api/hr/preview-email",
        headers={"X-User-Id": "Aryanshh"},
        json={"contact_id": target_contact["id"]},
    )
    assert prev_res.status_code == 200
    prev_json = prev_res.json()
    assert prev_json["resume_filename"] == "Aryanshh_Robotics_Resume.pdf"
    assert prev_json["resume_size_kb"] > 0.5
    assert target_contact["company"] in prev_json["subject"]

    # 4. 1-Click Send via mocked SMTP -> assert real MIME attachment is sent & logged
    sent_messages = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=15):
            self.host = host
            self.port = port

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
            assert password == "abcd efgh ijkl mnop"

        def sendmail(self, sender, recipient, raw_msg):
            sent_messages.append((sender, recipient, raw_msg))

    with patch("backend.services.hr_outreach.smtplib.SMTP", FakeSMTP):
        send_res = isolated_client.post(
            "/api/hr/send-email",
            headers={"X-User-Id": "Aryanshh"},
            json={"contact_id": target_contact["id"]},
        )

    assert send_res.status_code == 200, send_res.text
    send_data = send_res.json()
    assert send_data["success"] is True
    assert send_data["delivery_method"] == "smtp"
    assert send_data["status"] == "sent"
    assert len(sent_messages) == 1

    _, recipient, raw_email = sent_messages[0]
    assert recipient == target_contact["email"]
    parsed_mime = message_from_string(raw_email)
    attachments = [
        p.get_filename()
        for p in parsed_mime.walk()
        if p.get_content_disposition() == "attachment"
    ]
    assert "Aryanshh_Robotics_Resume.pdf" in attachments

    # 5. Verify outreach log recorded the sent email
    logs_res = isolated_client.get("/api/hr/outreach-logs", headers={"X-User-Id": "Aryanshh"})
    assert logs_res.status_code == 200
    assert logs_res.json()["count"] == 1
    assert logs_res.json()["logs"][0]["recipient_email"] == target_contact["email"]
    assert logs_res.json()["logs"][0]["status"] == "sent"


def test_gmail_draft_fallback_when_smtp_unconfigured(isolated_client):
    res = isolated_client.get("/api/hr/contacts?sector=robotics", headers={"X-User-Id": "Aryanshh"})
    contact = res.json()["contacts"][0]

    send_res = isolated_client.post(
        "/api/hr/send-email",
        headers={"X-User-Id": "Aryanshh"},
        json={"contact_id": contact["id"], "resume_source": "iim_pdf"},
    )
    assert send_res.status_code == 200
    data = send_res.json()
    assert data["success"] is True
    assert data["delivery_method"] == "gmail_draft"
    assert data["status"] == "drafted"
    assert "mail.google.com/mail/" in data["gmail_draft_url"]
    assert data["resume_filename"].endswith(".pdf")
