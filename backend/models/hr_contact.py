import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Text, Integer, Float, Boolean, DateTime, JSON
from backend.database import Base


def generate_uuid() -> str:
    return str(uuid.uuid4())


def get_utc_now() -> datetime:
    return datetime.now(timezone.utc)


class HRContact(Base):
    """Discovered HR / Recruiter / Talent contact for DeepTech roles."""
    __tablename__ = "hr_contacts"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    company = Column(String(180), nullable=False, index=True)
    domain = Column(String(180), nullable=False, index=True)
    hr_name = Column(String(180), default="Talent Acquisition Team")
    hr_role = Column(String(180), default="HR & Recruiting")
    email = Column(String(255), nullable=False, index=True)
    sector = Column(String(64), nullable=False, index=True)  # ai, datascience, robotics, drones, aviation
    company_type = Column(String(64), default="Startup")  # Startup, Scale-up, Enterprise, Research Lab
    location = Column(String(180), default="Global / Remote")
    open_roles = Column(JSON, default=list)
    careers_url = Column(String(512), default="")
    source = Column(String(80), default="Live Career Page")
    verification_status = Column(String(64), default="mx_verified")  # live_scraped, api_verified, mx_verified, unverified
    confidence_score = Column(Integer, default=75)
    notes = Column(Text, default="")
    last_verified_at = Column(DateTime, default=get_utc_now)
    created_at = Column(DateTime, default=get_utc_now)
    updated_at = Column(DateTime, default=get_utc_now, onupdate=get_utc_now)

    def to_dict(self):
        return {
            "id": self.id,
            "company": self.company,
            "domain": self.domain,
            "hr_name": self.hr_name,
            "hr_role": self.hr_role,
            "email": self.email,
            "sector": self.sector,
            "company_type": self.company_type,
            "location": self.location,
            "open_roles": self.open_roles or [],
            "careers_url": self.careers_url or "",
            "source": self.source,
            "verification_status": self.verification_status,
            "confidence_score": self.confidence_score,
            "notes": self.notes or "",
            "last_verified_at": self.last_verified_at.isoformat() if self.last_verified_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class HROutreachLog(Base):
    """Tracks every outreach email dispatched or drafted to an HR contact."""
    __tablename__ = "hr_outreach_logs"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(100), nullable=False, index=True)
    hr_contact_id = Column(String(64), nullable=True, index=True)
    recipient_email = Column(String(255), nullable=False, index=True)
    company = Column(String(180), default="")
    sector = Column(String(64), default="")
    subject = Column(String(300), nullable=False)
    body = Column(Text, nullable=False)
    resume_filename = Column(String(255), default="")
    resume_source = Column(String(64), default="uploaded")
    delivery_method = Column(String(64), default="smtp")  # smtp, gmail_draft
    status = Column(String(64), default="sent")  # sent, drafted, failed
    error_detail = Column(Text, default="")
    sent_at = Column(DateTime, default=get_utc_now, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "hr_contact_id": self.hr_contact_id,
            "recipient_email": self.recipient_email,
            "company": self.company,
            "sector": self.sector,
            "subject": self.subject,
            "body": self.body,
            "resume_filename": self.resume_filename,
            "resume_source": self.resume_source,
            "delivery_method": self.delivery_method,
            "status": self.status,
            "error_detail": self.error_detail or "",
            "sent_at": self.sent_at.isoformat() if self.sent_at else None,
        }


class HRSettings(Base):
    """Per-user SMTP credentials, enrichment API keys, and outreach email templates."""
    __tablename__ = "hr_settings"

    user_id = Column(String(100), primary_key=True)
    smtp_host = Column(String(180), default="smtp.gmail.com")
    smtp_port = Column(Integer, default=587)
    smtp_user = Column(String(255), default="")
    smtp_password = Column(String(255), default="")
    sender_name = Column(String(180), default="")
    hunter_api_key = Column(String(255), default="")
    apollo_api_key = Column(String(255), default="")
    default_resume_source = Column(String(64), default="auto")  # auto | uploaded | iim_pdf | iim_docx
    default_iim_theme = Column(String(64), default="classic")
    email_subject_template = Column(
        String(300),
        default="Application for {{role}} at {{company}} - {{candidate_name}}",
    )
    email_body_template = Column(
        Text,
        default=(
            "{{hr_greeting}},\n\n"
            "I am reaching out regarding {{role}} opportunities at {{company}} in the {{sector_label}} space. "
            "{{pitch}}\n\n"
            "My core technical toolkit includes {{skills}}.\n"
            "{{portfolio_links}}\n\n"
            "I have attached my resume ({{resume_filename}}) for your review. "
            "I would welcome a brief conversation about how I can contribute to your engineering and research teams.\n\n"
            "Best regards,\n"
            "{{candidate_name}}\n"
            "{{candidate_contact}}"
        ),
    )
    preview_before_send = Column(Boolean, default=False)
    updated_at = Column(DateTime, default=get_utc_now, onupdate=get_utc_now)


class NearbyStartup(Base):
    """Geo-located startup / tech company discovered near the candidate with contact details."""
    __tablename__ = "nearby_startups"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    name = Column(String(200), nullable=False, index=True)
    domain = Column(String(180), default="", index=True)
    sector = Column(String(64), default="ai", index=True)
    entity_type = Column(String(64), default="startup", index=True)  # startup | new_company | hiring_company
    is_actively_hiring = Column(Boolean, default=True, index=True)
    founded_year = Column(String(20), default="")
    latitude = Column(Float, nullable=False, index=True)
    longitude = Column(Float, nullable=False, index=True)
    address = Column(String(300), default="")
    city = Column(String(150), default="")
    phone = Column(String(80), default="")
    email = Column(String(255), default="", index=True)
    linkedin_url = Column(String(400), default="")
    website_url = Column(String(400), default="")
    hr_name = Column(String(180), default="Talent & Recruiting Team")
    hr_role = Column(String(180), default="HR & Recruiting")
    open_roles = Column(JSON, default=list)
    source = Column(String(80), default="OpenStreetMap Live")
    verification_status = Column(String(64), default="live_map")
    hr_contact_id = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=get_utc_now)
    updated_at = Column(DateTime, default=get_utc_now, onupdate=get_utc_now)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "domain": self.domain or "",
            "sector": self.sector or "ai",
            "entity_type": self.entity_type or "startup",
            "is_actively_hiring": bool(self.is_actively_hiring),
            "founded_year": self.founded_year or "",
            "latitude": self.latitude,
            "longitude": self.longitude,
            "address": self.address or "",
            "city": self.city or "",
            "phone": self.phone or "",
            "email": self.email or "",
            "linkedin_url": self.linkedin_url or "",
            "website_url": self.website_url or "",
            "hr_name": self.hr_name or "Talent & Recruiting Team",
            "hr_role": self.hr_role or "HR & Recruiting",
            "open_roles": self.open_roles or [],
            "source": self.source or "OpenStreetMap Live",
            "verification_status": self.verification_status or "live_map",
            "hr_contact_id": self.hr_contact_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
