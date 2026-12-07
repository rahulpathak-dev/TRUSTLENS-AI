from pydantic import BaseModel, EmailStr, Field, ConfigDict
from typing import Literal
from datetime import date, datetime
from uuid import UUID

class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    role: str = "user"
class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
class AccessTokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
class SearchRequest(BaseModel):
    uploaded_image_id: UUID
    collection: str | None = None
    image_type: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    threshold: float = Field(default=0.2, ge=-1, le=1)
    limit: int = Field(default=12, ge=1, le=50)
class PublicWebSearchRequest(BaseModel):
    consent: bool
class SaveSearchResultRequest(BaseModel):
    search_id: UUID
class PageMeta(BaseModel):
    total: int
    limit: int
    offset: int
class SearchResultItemOut(BaseModel):
    id: str
    source_type: Literal["authorized_collection", "public_web"]
    platform: str
    provider: str
    publisher_name: str | None = None
    title: str | None = None
    source_url: str | None = None
    original_source_url: str | None = None
    thumbnail: str | None = None
    similarity_score: float | None = None
    score_kind: str
    match_category: Literal[
        "exact_or_near_exact", "high_visual_similarity", "partial_or_cropped_match",
        "possible_related_image", "text_only_or_keyword_related",
    ]
    match_method: str
    evidence: dict
    verification_status: str
    discovered_at: datetime | None = None
    collection_id: str | None = None
class CoverageProviderOut(BaseModel):
    id: str
    category: str
    status: str
    message: str | None = None
    searched: bool
    attempted: bool
    requires_explicit_image_consent: bool | None = None
class NotSearchedProviderOut(BaseModel):
    id: str
    status: str
class CollectionCoverageOut(BaseModel):
    status: str
    searched: bool
    method: str
class SearchCoverageOut(BaseModel):
    search_id: str
    search_status: str
    completion_status: str
    providers_searched: list[str]
    providers_not_searched: list[NotSearchedProviderOut]
    providers: list[CoverageProviderOut]
    authorized_collection_search: CollectionCoverageOut
    limitations: list[str]
class SearchResultsOut(BaseModel):
    search_id: UUID
    status: str
    items: list[SearchResultItemOut]
    providers: dict
    pagination: PageMeta
    coverage: SearchCoverageOut
class SearchHistoryItemOut(BaseModel):
    id: str
    uploaded_image_id: str
    filename: str | None = None
    status: str
    result_count: int
    created_at: datetime
    coverage: SearchCoverageOut
class SearchHistoryOut(BaseModel):
    items: list[SearchHistoryItemOut]
    pagination: PageMeta
class SaveSearchResultOut(BaseModel):
    id: str
    status: str
    result: SearchResultItemOut | None = None
class SavedSearchResultOut(BaseModel):
    id: str
    search_id: str
    result_key: str
    result_type: str
    saved_at: datetime
    result: SearchResultItemOut
class SavedSearchResultsOut(BaseModel):
    items: list[SavedSearchResultOut]
    pagination: PageMeta
class SearchReportOut(BaseModel):
    search_id: str
    filename: str
    generated_at: datetime
    image: dict
    status: str
    results: list[SearchResultItemOut]
    coverage: SearchCoverageOut
    limitations: list[str]
class ForensicRequest(BaseModel):
    uploaded_image_id: UUID
class ReportGenerateRequest(BaseModel):
    search_id: UUID | None = None
    forensic_analysis_id: UUID | None = None
class RetentionUpdate(BaseModel):
    retention_days: int | None = Field(default=None, ge=7, le=365)
class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=10, max_length=128)
class PageResponse(BaseModel):
    items: list
    pagination: PageMeta
class VerificationIn(BaseModel):
    statement: str = Field(min_length=10, max_length=2000)
    consent: bool
    profile_name: str | None = Field(default=None, max_length=160)
    profile_url: str | None = Field(default=None, max_length=1000)
    ownership_confirmed: bool = False
class ReportIn(BaseModel):
    analysis_id: UUID | None = None
    description: str = Field(min_length=10, max_length=4000)
    suspected_profile_url: str | None = Field(default=None, max_length=1000)
    public_image_reference: str | None = Field(default=None, max_length=1000)
    supporting_evidence: str | None = Field(default=None, max_length=4000)
class SearchIn(BaseModel):
    collection: str | None = None
    image_type: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    threshold: float = Field(default=0.2, ge=-1, le=1)
    limit: int = Field(default=12, ge=1, le=50)
class ReviewIn(BaseModel):
    status: str
    note: str = Field(min_length=3, max_length=2000)
class AdminUserUpdate(BaseModel):
    role: Literal["user", "moderator", "admin"]
    status: Literal["active", "suspended"]
