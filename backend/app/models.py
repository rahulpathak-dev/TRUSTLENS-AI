import uuid
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, Uuid, UniqueConstraint, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base

def now() -> datetime:
    return datetime.now(timezone.utc)

class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)

class SoftDeleted:
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

class User(Timestamped, Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="user", nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    profile: Mapped["UserProfile"] = relationship(back_populates="user", cascade="all, delete-orphan", uselist=False)
    uploads: Mapped[list["UploadedImage"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    sessions: Mapped[list["UserSession"]] = relationship(back_populates="user", cascade="all, delete-orphan")

class UserProfile(Timestamped, Base):
    __tablename__ = "user_profiles"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    public_bio: Mapped[str | None] = mapped_column(String(500), nullable=True)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user: Mapped[User] = relationship(back_populates="profile")
    __table_args__ = (CheckConstraint("retention_days IS NULL OR (retention_days >= 7 AND retention_days <= 365)", name="ck_profile_retention_range"),)

class UserSession(Timestamped, Base):
    __tablename__ = "user_sessions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(128), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    user: Mapped[User] = relationship(back_populates="sessions")

class UploadedImage(Timestamped, SoftDeleted, Base):
    __tablename__ = "uploaded_images"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(80))
    file_size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    phash: Mapped[str] = mapped_column(String(32), index=True)
    image_path: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(30), default="processed", index=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    user: Mapped[User] = relationship(back_populates="uploads")
    embeddings: Mapped[list["ImageEmbedding"]] = relationship(back_populates="uploaded_image", cascade="all, delete-orphan")
    searches: Mapped[list["VisualSearch"]] = relationship(back_populates="uploaded_image", cascade="all, delete-orphan")
    forensic_analyses: Mapped[list["ForensicAnalysis"]] = relationship(back_populates="uploaded_image", cascade="all, delete-orphan")
    __table_args__ = (Index("ix_upload_owner_hash", "user_id", "sha256"),)

class ImageCollection(Timestamped, SoftDeleted, Base):
    __tablename__ = "image_collections"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    authorization_status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    consent_reference: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_searchable: Mapped[bool] = mapped_column(Boolean, default=False)
    embeddings: Mapped[list["ImageEmbedding"]] = relationship(back_populates="collection", cascade="all, delete-orphan")

class ImageEmbedding(Timestamped, Base):
    __tablename__ = "image_embeddings"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    collection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("image_collections.id", ondelete="CASCADE"), index=True)
    uploaded_image_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("uploaded_images.id", ondelete="CASCADE"), nullable=True, index=True)
    source_reference: Mapped[str] = mapped_column(String(1000))
    image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    authorization_reference: Mapped[str] = mapped_column(String(500))
    image_type: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    source_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    vector: Mapped[list] = mapped_column(JSON)
    model_name: Mapped[str] = mapped_column(String(160))
    vector_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    collection: Mapped[ImageCollection] = relationship(back_populates="embeddings")
    uploaded_image: Mapped[UploadedImage | None] = relationship(back_populates="embeddings")
    matches: Mapped[list["ImageMatch"]] = relationship(back_populates="embedding")
    __table_args__ = (UniqueConstraint("collection_id", "source_reference", name="uq_collection_source_ref"),)

class VisualSearch(Timestamped, SoftDeleted, Base):
    __tablename__ = "visual_searches"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    uploaded_image_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("uploaded_images.id", ondelete="CASCADE"), index=True)
    collection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("image_collections.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    provider_results: Mapped[dict] = mapped_column(JSON, default=dict)
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    query_embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    uploaded_image: Mapped[UploadedImage] = relationship(back_populates="searches")
    matches: Mapped[list["ImageMatch"]] = relationship(back_populates="search", cascade="all, delete-orphan")

class ImageMatch(Timestamped, Base):
    __tablename__ = "image_matches"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    search_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("visual_searches.id", ondelete="CASCADE"), index=True)
    embedding_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("image_embeddings.id", ondelete="CASCADE"), index=True)
    cosine_score: Mapped[float] = mapped_column(Float)
    normalized_score: Mapped[float] = mapped_column(Float)
    combined_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    match_category: Mapped[str] = mapped_column(String(50), default="possible_related_image", nullable=False)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    explanation: Mapped[str] = mapped_column(String(1000))
    search: Mapped[VisualSearch] = relationship(back_populates="matches")
    embedding: Mapped[ImageEmbedding] = relationship(back_populates="matches")
    __table_args__ = (UniqueConstraint("search_id", "embedding_id", name="uq_search_embedding"), Index("ix_match_search_score", "search_id", "cosine_score"))

class SavedSearchResult(Timestamped, Base):
    __tablename__ = "saved_search_results"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    search_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("visual_searches.id", ondelete="CASCADE"), index=True)
    result_key: Mapped[str] = mapped_column(String(128))
    result_type: Mapped[str] = mapped_column(String(40))
    result_data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "search_id", "result_key", name="uq_saved_result_owner_search_key"),)

class ForensicAnalysis(Timestamped, Base):
    __tablename__ = "forensic_analyses"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    uploaded_image_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("uploaded_images.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="complete", index=True)
    findings: Mapped[dict] = mapped_column(JSON)
    uploaded_image: Mapped[UploadedImage] = relationship(back_populates="forensic_analyses")

class VerificationRequest(Timestamped, Base):
    __tablename__ = "verification_requests"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    profile_name: Mapped[str] = mapped_column(String(160))
    profile_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    statement: Mapped[str] = mapped_column(Text)
    verification_image_path: Mapped[str] = mapped_column(String(500))
    consent: Mapped[bool] = mapped_column(Boolean, default=False)
    ownership_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

class ImpersonationReport(Timestamped, Base):
    __tablename__ = "impersonation_reports"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    search_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("visual_searches.id", ondelete="SET NULL"), nullable=True, index=True)
    uploaded_image_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("uploaded_images.id", ondelete="SET NULL"), nullable=True, index=True)
    suspected_profile_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    public_image_reference: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    description: Mapped[str] = mapped_column(Text)
    supporting_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

class GeneratedReport(Timestamped, SoftDeleted, Base):
    __tablename__ = "generated_reports"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    search_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("visual_searches.id", ondelete="SET NULL"), nullable=True, index=True)
    forensic_analysis_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("forensic_analyses.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="complete", index=True)
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    report_data: Mapped[dict] = mapped_column(JSON)

class Notification(Timestamped, Base):
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(String(1000))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class AuditLog(Timestamped, Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    admin_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    subject_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)

class Subscription(Timestamped, Base):
    __tablename__ = "subscriptions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(40), default="unconfigured")
    provider_subscription_ref: Mapped[str | None] = mapped_column(String(200), unique=True, nullable=True)
    plan_code: Mapped[str] = mapped_column(String(40), default="free")
    status: Mapped[str] = mapped_column(String(30), default="inactive", index=True)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class PaymentRecord(Timestamped, Base):
    __tablename__ = "payment_records"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(40))
    provider_payment_ref: Mapped[str] = mapped_column(String(200), unique=True)
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(30), index=True)

# Transitional aliases keep the existing UI/API working while `/api/v1` is migrated.
Analysis = UploadedImage
UserReport = ImpersonationReport
AdminAudit = AuditLog
