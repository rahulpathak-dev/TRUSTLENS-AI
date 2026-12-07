import csv
import json
import textwrap
from pathlib import Path
from io import BytesIO, StringIO
from datetime import date, datetime, timezone
import asyncio
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Form, Response, Cookie, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, text
from sqlalchemy.exc import SQLAlchemyError
from redis.exceptions import RedisError
from reportlab.pdfgen import canvas
from PIL import Image
from urllib.parse import urlsplit
from .config import settings
from .db import get_db
from .models import User, UserSession, Analysis, VerificationRequest, UserReport, AdminAudit, UserProfile, ForensicAnalysis, VisualSearch, ImageMatch, ImageCollection, ImageEmbedding, SavedSearchResult, GeneratedReport, Notification, AuditLog
from .schemas import Credentials, AuthOut, UserOut, AccessTokenOut, ReportIn, SearchIn, SearchRequest, PublicWebSearchRequest, SaveSearchResultRequest, SearchCoverageOut, SearchResultsOut, SearchHistoryOut, SaveSearchResultOut, SavedSearchResultsOut, SearchReportOut, ForensicRequest, ReportGenerateRequest, ReviewIn, RetentionUpdate, DeleteAccountRequest, AdminUserUpdate
from .auth import hash_password, verify_password, token_for, current_user, require_admin, require_moderator, create_refresh_session, rotate_refresh_session, revoke_refresh_session
from .analysis import inspect_image, ALLOWED
from .retention import retention_worker
from .rate_limit import rate_limit_middleware
from .file_scanner import scan_bytes
from .public_search import provider_catalog, search_public_web

@asynccontextmanager
async def lifespan(app: FastAPI):
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    app.state.retention_task = asyncio.create_task(retention_worker())
    try:
        yield
    finally:
        task = getattr(app.state, "retention_task", None)
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

app = FastAPI(title="TRUSTLENS AI API", version="1.0.0", description="Privacy-first analysis for authorized image collections and optional consent-based public web image search. Does not identify people.", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")], allow_credentials=True, allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])
app.middleware("http")(rate_limit_middleware)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/ready")
def readiness(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    if settings.async_search_enabled:
        try:
            import redis
            with redis.Redis.from_url(
                settings.celery_broker_url,
                socket_connect_timeout=2,
                socket_timeout=2,
            ) as connection:
                connection.ping()
        except (RedisError, ValueError) as exc:
            raise HTTPException(status_code=503, detail="Search queue is unavailable") from exc
    return {"status": "ready"}

@app.get("/api/config")
def public_config():
    return {"max_upload_mb": settings.max_upload_mb, "retention_days": settings.upload_retention_days}

@app.post("/api/v1/auth/register", response_model=AuthOut, status_code=201)
@app.post("/api/auth/register", response_model=AuthOut, status_code=201, include_in_schema=False)
def register(body: Credentials, response: Response, db: Session = Depends(get_db)):
    email = str(body.email).lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(409, "Email already registered")
    # Roles must never be assigned from a self-asserted email address. Email
    # verification is an external integration; initial admins are provisioned
    # explicitly by an operator with `python -m app.manage promote-admin`.
    user = User(email=email, password_hash=hash_password(body.password), role="user")
    user.profile = UserProfile()
    db.add(user); db.commit(); db.refresh(user)
    refresh_token = create_refresh_session(db, user)
    response.set_cookie("trustlens_refresh", refresh_token, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=settings.refresh_token_days * 86400, path="/api/v1/auth")
    return {"access_token": token_for(user), "user": user}

@app.post("/api/v1/auth/login", response_model=AuthOut)
@app.post("/api/auth/login", response_model=AuthOut, include_in_schema=False)
def login(body: Credentials, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter_by(email=str(body.email).lower()).first()
    if not user or user.status != "active" or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect")
    refresh_token = create_refresh_session(db, user)
    response.set_cookie("trustlens_refresh", refresh_token, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=settings.refresh_token_days * 86400, path="/api/v1/auth")
    return {"access_token": token_for(user), "user": user}

@app.post("/api/v1/auth/logout")
def logout(response: Response, refresh_token: str | None = Cookie(default=None, alias="trustlens_refresh"), db: Session = Depends(get_db)):
    revoke_refresh_session(db, refresh_token)
    response.delete_cookie("trustlens_refresh", path="/api/v1/auth", secure=settings.cookie_secure, httponly=True, samesite="lax")
    return {"status": "logged_out"}

@app.post("/api/v1/auth/refresh", response_model=AccessTokenOut)
def refresh(response: Response, refresh_token: str | None = Cookie(default=None, alias="trustlens_refresh"), db: Session = Depends(get_db)):
    if not refresh_token:
        raise HTTPException(401, "Refresh session is required")
    rotated = rotate_refresh_session(db, refresh_token)
    if not rotated:
        response.delete_cookie("trustlens_refresh", path="/api/v1/auth", secure=settings.cookie_secure, httponly=True, samesite="lax")
        raise HTTPException(401, "Refresh session is invalid or expired")
    user, next_token = rotated
    response.set_cookie("trustlens_refresh", next_token, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=settings.refresh_token_days * 86400, path="/api/v1/auth")
    return {"access_token": token_for(user)}

@app.post("/api/v1/auth/forgot-password")
def forgot_password(body: dict):
    raise HTTPException(501, "Password reset email is unavailable until an email provider is configured")

@app.post("/api/v1/auth/reset-password")
def reset_password(body: dict):
    raise HTTPException(501, "Password reset is unavailable until an email provider is configured")

@app.get("/api/v1/auth/me", response_model=UserOut)
@app.get("/api/auth/me", response_model=UserOut, include_in_schema=False)
def me(user: User = Depends(current_user)):
    return user

@app.post("/api/v1/images/upload", status_code=201)
@app.post("/api/analyses", status_code=201, include_in_schema=False)
async def create_analysis(file: UploadFile = File(...), consent: bool = Form(...), collection: str | None = Form(None), image_type: str | None = Form(None), date_from: date | None = Form(None), date_to: date | None = Form(None), threshold: float = Form(0.2, ge=-1, le=1), user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not consent:
        raise HTTPException(400, "Confirm that you have permission to submit this image")
    if file.content_type not in ALLOWED:
        raise HTTPException(415, "Upload a JPEG, PNG, or WebP image")
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Image exceeds {settings.max_upload_mb} MB")
    try:
        scan_status = scan_bytes(data)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    if scan_status == "infected":
        raise HTTPException(422, "Upload was rejected by the malware scanner")
    try:
        result = inspect_image(data)
    except Exception:
        raise HTTPException(400, "Image could not be decoded")
    expected_format = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[file.content_type]
    if result["format"] != expected_format:
        raise HTTPException(415, "Image content does not match its declared file type")
    result["file_scan_status"] = scan_status
    exact = db.query(Analysis.id).filter_by(user_id=user.id, sha256=result["sha256"], deleted_at=None).first()
    query_hash = int(result["phash"], 16)
    near = None
    candidates = db.query(Analysis.id, Analysis.phash).filter_by(
        user_id=user.id, deleted_at=None
    ).order_by(Analysis.created_at.desc()).limit(1000).yield_per(100)
    for existing_id, existing_phash in candidates:
        if (query_hash ^ int(existing_phash, 16)).bit_count() <= 5:
            near = existing_id
            break
    result["duplicate"] = {"exact": exact is not None, "similar_existing_analysis_id": str(near) if near else None}
    if settings.async_search_enabled:
        result["similarity"] = {"status": "queued", "matches": [], "message": "Forensics are complete. Authorized collection search is queued."}
    else:
        from .vector_search import search as visual_search
        try:
            with Image.open(BytesIO(data)) as image:
                result["similarity"] = visual_search(image, collection=collection, image_type=image_type, date_from=date_from.isoformat() if date_from else None, date_to=date_to.isoformat() if date_to else None, threshold=threshold, query_sha256=result["sha256"])
        except Exception:
            result["similarity"] = {"status": "unavailable", "matches": [], "message": "Image forensics completed, but the configured OpenCLIP model is unavailable. Check the model cache and service logs."}
    path = Path(settings.upload_dir) / f"{uuid.uuid4().hex}.image"
    path.write_bytes(data)
    row = Analysis(user_id=user.id, filename=(file.filename or "upload")[:255], content_type=file.content_type, file_size_bytes=len(data), sha256=result["sha256"], phash=result["phash"], image_path=str(path), result=result)
    db.add(row); db.flush()
    findings = {key: value for key, value in result.items() if key not in {"similarity", "duplicate", "thumbnail"}}
    forensic = ForensicAnalysis(user_id=user.id, uploaded_image_id=row.id, status="complete", findings=findings)
    db.add(forensic)
    search_record = persist_search(db, user, row, result, {"collection": collection, "image_type": image_type, "date_from": date_from.isoformat() if date_from else None, "date_to": date_to.isoformat() if date_to else None, "threshold": threshold})
    result["similarity"]["search_id"] = str(search_record.id)
    row.result = result
    db.commit(); db.refresh(row)
    db.add(Notification(user_id=user.id, kind="image_analysis_completed", title="Image analysis complete", message="Forensic analysis is complete; visual collection search is queued." if settings.async_search_enabled else "Your image forensic analysis and authorized collection search have finished.", reference_id=search_record.id)); db.commit()
    if settings.async_search_enabled:
        try:
            from .worker import process_visual_search
            process_visual_search.delay(str(search_record.id))
        except Exception:
            search_record.status = "failed"; search_record.error_code = "queue_unavailable"
            result["similarity"] = {"status": "unavailable", "matches": [], "search_id": str(search_record.id), "message": "Search worker is unavailable. Please retry when the worker is online."}
            row.result = result; db.commit()
    return {"id": row.id, "filename": row.filename, "created_at": row.created_at, "result": result}

def persist_search(db: Session, user: User, uploaded: Analysis, result: dict, filters: dict) -> VisualSearch:
    similarity = result.get("similarity", {})
    query_vector = similarity.pop("query_embedding", None)
    collection = db.query(ImageCollection).filter_by(slug=filters.get("collection"), is_searchable=True).first() if filters.get("collection") else None
    search = VisualSearch(user_id=user.id, uploaded_image_id=uploaded.id, collection_id=collection.id if collection else None,
                          status=similarity.get("status", "unavailable"), filters=filters,
                          result_count=len(similarity.get("matches", [])), query_embedding=query_vector)
    db.add(search); db.flush()
    for match in similarity.get("matches", []):
        asset = db.query(ImageEmbedding).join(ImageCollection).filter(
            ImageCollection.slug == match.get("collection_id"), ImageEmbedding.vector_index == match.get("index_position")
        ).first()
        if asset:
            db.add(ImageMatch(search_id=search.id, embedding_id=asset.id, cosine_score=match["score"],
                              normalized_score=match["score_percent"], combined_score=match.get("combined_score"),
                              match_category=match.get("match_category", "possible_related_image"),
                              evidence=match.get("evidence", {}), explanation=match["explanation"]))
        match.pop("index_position", None)
    return search

@app.delete("/api/v1/images/{id}")
@app.delete("/api/analyses/{id}", include_in_schema=False)
def delete_analysis(id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = owned_analysis(id, user, db)
    search_ids = [value[0] for value in db.query(VisualSearch.id).filter_by(uploaded_image_id=row.id).all()]
    forensic_ids = [value[0] for value in db.query(ForensicAnalysis.id).filter_by(uploaded_image_id=row.id).all()]
    report_query = db.query(GeneratedReport).filter(or_(GeneratedReport.search_id.in_(search_ids) if search_ids else False,
                                                          GeneratedReport.forensic_analysis_id.in_(forensic_ids) if forensic_ids else False))
    report_query.delete(synchronize_session=False)
    if search_ids:
        db.query(SavedSearchResult).filter(SavedSearchResult.search_id.in_(search_ids)).delete(synchronize_session=False)
    path = Path(row.image_path).resolve()
    root = Path(settings.upload_dir).resolve()
    if path.is_relative_to(root) and path.is_file():
        path.unlink()
    db.delete(row); db.commit()
    return {"status": "deleted"}

def owned_analysis(id: uuid.UUID, user: User, db: Session):
    row = db.query(Analysis).filter_by(id=id, user_id=user.id, deleted_at=None).first()
    if not row:
        raise HTTPException(404, "Analysis not found")
    return row

@app.get("/api/analyses")
def analyses(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"id": r.id, "filename": r.filename, "created_at": r.created_at, "result": r.result} for r in db.query(Analysis).filter_by(user_id=user.id, deleted_at=None).order_by(Analysis.created_at.desc()).limit(100)]

@app.get("/api/v1/images")
def list_images(limit: int = 25, offset: int = 0, status: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    limit = max(1, min(limit, 100)); offset = max(0, offset)
    query = db.query(Analysis).filter_by(user_id=user.id, deleted_at=None)
    if status:
        query = query.filter_by(status=status)
    total = query.count()
    items = query.order_by(Analysis.created_at.desc()).offset(offset).limit(limit).all()
    return {"items": [{"id": r.id, "filename": r.filename, "created_at": r.created_at, "status": r.status, "result": r.result} for r in items], "pagination": {"total": total, "limit": limit, "offset": offset}}

@app.get("/api/dashboard/stats")
def dashboard_stats(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from collections import Counter
    from datetime import timedelta
    daily = Counter(); processing = Counter(); matches_by_bucket = Counter(); searches = 0
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=13)
    rows = db.query(Analysis).filter_by(user_id=user.id).order_by(Analysis.created_at.desc()).limit(1000).all()
    for row in rows:
        stamp = row.created_at.date().isoformat()
        if row.created_at.date() >= cutoff:
            daily[stamp] += 1
        similarity = row.result.get("similarity", {})
        status = similarity.get("status", "not_configured")
        processing[status] += 1
        if status == "complete":
            count = len(similarity.get("matches", []))
            matches_by_bucket["0 matches" if count == 0 else "1-3 matches" if count <= 3 else "4+ matches"] += 1
            searches += 1
    series = [{"date": (cutoff + timedelta(days=i)).isoformat(), "analyses": daily[(cutoff + timedelta(days=i)).isoformat()]} for i in range(14)]
    return {"searches_completed": searches, "analyses_over_time": series,
            "processing": [{"status": key, "count": value} for key, value in processing.items()],
            "match_distribution": [{"range": key, "count": value} for key, value in matches_by_bucket.items()]}

@app.get("/api/v1/search/collections")
@app.get("/api/search/collections")
def search_collections(user: User = Depends(current_user)):
    from .vector_search import configured, MANIFEST_PATH
    if not configured():
        return {"status": "not_configured", "collections": [], "image_types": []}
    import json
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assets = manifest.get("assets", []) if isinstance(manifest, dict) else manifest
    return {"status": "ready", "collections": sorted({a["collection_id"] for a in assets}), "image_types": sorted({a["image_type"] for a in assets if a.get("image_type")})}

@app.get("/api/v1/search/providers")
def search_providers(user: User = Depends(current_user)):
    return provider_catalog()

def _safe_http_link(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value

def _search_result_items(db: Session, record: VisualSearch) -> list[dict]:
    matches = (
        db.query(ImageMatch, ImageEmbedding, ImageCollection)
        .join(ImageEmbedding, ImageMatch.embedding_id == ImageEmbedding.id)
        .join(ImageCollection, ImageEmbedding.collection_id == ImageCollection.id)
        .filter(ImageMatch.search_id == record.id)
        .all()
    )
    items = []
    from .vector_search import _thumbnail
    for match, embedding, collection in matches:
        source_url = _safe_http_link(embedding.source_reference)
        score = match.combined_score
        score_method = (
            "Weighted OpenCLIP, perceptual-hash, and aspect-ratio evidence; heuristic, not a probability."
            if score is not None
            else "Normalized OpenCLIP cosine scale from a search created before evidence scoring."
        )
        items.append({
            "id": str(match.id),
            "source_type": "authorized_collection",
            "platform": collection.slug,
            "provider": "TrustLens authorized collection index",
            "publisher_name": None,
            "title": embedding.source_reference,
            "source_url": source_url,
            "original_source_url": source_url,
            "thumbnail": _thumbnail(embedding.image_path) if embedding.image_path else None,
            "similarity_score": score if score is not None else match.normalized_score,
            "score_kind": "heuristic_visual_score" if score is not None else "normalized_cosine_scale",
            "match_category": match.match_category,
            "match_method": score_method,
            "evidence": match.evidence or {"openclip_cosine": match.cosine_score},
            "verification_status": "computed_against_authorized_collection",
            "discovered_at": match.created_at.isoformat(),
            "collection_id": collection.slug,
        })

    provider_results = record.provider_results or {}
    if isinstance(provider_results, dict):
        for item in provider_results.get("items", []):
            if not isinstance(item, dict):
                continue
            source_url = _safe_http_link(item.get("source_url"))
            if not source_url:
                continue
            match_type = item.get("match_type")
            category = {
                "full": "exact_or_near_exact",
                "partial": "partial_or_cropped_match",
            }.get(match_type, "possible_related_image")
            image_urls = [
                url for value in item.get("matching_image_urls", [])
                if (url := _safe_http_link(value))
            ]
            items.append({
                "id": str(item.get("id", "")),
                "source_type": "public_web",
                "platform": "Public web",
                "provider": item.get("provider") or provider_results.get("provider") or "Unknown provider",
                "publisher_name": item.get("publisher_name"),
                "title": item.get("page_title"),
                "source_url": source_url,
                "original_source_url": image_urls[0] if image_urls else None,
                "thumbnail": None,
                "similarity_score": None,
                "score_kind": "provider_match_type_only",
                "match_category": category,
                "match_method": (
                    "Google Cloud Vision Web Detection provider-reported match type; "
                    "TrustLens did not independently download or score this image."
                ),
                "evidence": {"provider_match_type": match_type, "matching_image_urls": image_urls},
                "verification_status": "provider_reported_not_independently_verified",
                "discovered_at": item.get("discovered_at") or provider_results.get("searched_at"),
                "collection_id": None,
            })
    return items

def _search_coverage(record: VisualSearch) -> dict:
    provider_results = record.provider_results or {}
    catalog = provider_catalog()["providers"]
    providers = []
    for provider in catalog:
        if provider["id"] == "google_cloud_vision_web_detection":
            result_status = provider_results.get("status") if isinstance(provider_results, dict) else None
            if result_status:
                status = result_status
            elif provider["status"] == "enabled":
                status = "consent_required"
            else:
                status = "not_configured"
            providers.append({
                **provider,
                "status": status,
                "searched": result_status == "complete",
                "attempted": result_status in {"complete", "unavailable"},
            })
        else:
            providers.append({**provider, "searched": False, "attempted": False})
    local_status = record.status
    sources_searched = [
        provider["id"] for provider in providers if provider["searched"]
    ]
    completion_status = (
        "in_progress" if local_status in {"queued", "processing"}
        else "completed"
    )
    return {
        "search_id": str(record.id),
        "search_status": record.status,
        "completion_status": completion_status,
        "providers_searched": sources_searched,
        "providers_not_searched": [
            {"id": provider["id"], "status": provider["status"]}
            for provider in providers if not provider["searched"]
        ],
        "providers": providers,
        "authorized_collection_search": {
            "status": local_status,
            "searched": local_status == "complete",
            "method": "OpenCLIP embeddings with perceptual-hash, crop-tolerant, and aspect-ratio evidence when candidate files are available.",
        },
        "limitations": [
            "Only the providers listed as searched were actually called.",
            "Public-web provider match types are not independently verified similarity scores.",
            "No social media platform is searched by this deployment.",
            "Coverage is limited to publicly accessible pages returned by configured providers; it is not exhaustive.",
        ],
    }

@app.get("/api/v1/images/{id}")
@app.get("/api/analyses/{id}", include_in_schema=False)
def analysis_detail(id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = owned_analysis(id, user, db)
    return {"id": r.id, "filename": r.filename, "created_at": r.created_at, "result": r.result}

@app.post("/api/v1/search", status_code=201)
def create_visual_search(body: SearchRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    uploaded = owned_analysis(body.uploaded_image_id, user, db)
    if body.date_from and body.date_to and body.date_from > body.date_to:
        raise HTTPException(422, "date_from must not be after date_to")
    if settings.async_search_enabled:
        similarity = {"status": "queued", "matches": [], "message": "Authorized collection search is queued."}
    else:
        from .vector_search import search as visual_search
        try:
            with Image.open(uploaded.image_path) as image:
                similarity = visual_search(image, collection=body.collection, image_type=body.image_type,
                    date_from=body.date_from.isoformat() if body.date_from else None,
                    date_to=body.date_to.isoformat() if body.date_to else None, threshold=body.threshold, limit=body.limit,
                    query_sha256=uploaded.sha256)
        except Exception as exc:
            raise HTTPException(503, "Authorized collection search is unavailable; check the index and model worker") from exc
    data = {"similarity": similarity}
    record = persist_search(db, user, uploaded, data, body.model_dump(mode="json"))
    similarity["search_id"] = str(record.id)
    uploaded.result = {**uploaded.result, "similarity": similarity}
    if not settings.async_search_enabled:
        db.add(Notification(user_id=user.id, kind="search_completed", title="Visual search complete", message="Your authorized collection search has finished.", reference_id=record.id))
    db.commit()
    if settings.async_search_enabled:
        try:
            from .worker import process_visual_search
            process_visual_search.delay(str(record.id))
        except Exception:
            record.status = "failed"; record.error_code = "queue_unavailable"
            similarity = {"status": "unavailable", "matches": [], "search_id": str(record.id), "message": "Search worker is unavailable. Please retry when the worker is online."}
            uploaded.result = {**uploaded.result, "similarity": similarity}; db.commit()
    return {"id": record.id, "status": record.status, "result_count": record.result_count, "similarity": similarity}

@app.get("/api/v1/search/{search_id}")
def get_visual_search(search_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    return {"id": record.id, "status": record.status, "filters": record.filters, "result_count": record.result_count,
            "provider_results": record.provider_results, "created_at": record.created_at}

@app.get("/api/v1/search/{search_id}/coverage", response_model=SearchCoverageOut)
def get_search_coverage(search_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    return _search_coverage(record)

@app.post("/api/v1/search/{search_id}/public-web")
def public_footprint_search(search_id: uuid.UUID, body: PublicWebSearchRequest,
                            user: User = Depends(current_user), db: Session = Depends(get_db)):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    configured = next(
        provider for provider in provider_catalog()["providers"]
        if provider["id"] == "google_cloud_vision_web_detection"
    )
    if configured["status"] != "enabled":
        return {
            "status": "not_configured",
            "provider": "google_cloud_vision_web_detection",
            "items": [],
            "message": "Public web search is not configured for this deployment. No external request was made.",
        }
    if not body.consent:
        raise HTTPException(400, "Explicit consent is required before sending this image to the public web search provider")
    uploaded = owned_analysis(record.uploaded_image_id, user, db)
    try:
        image_bytes = Path(uploaded.image_path).read_bytes()
    except OSError as exc:
        raise HTTPException(410, "The stored image is no longer available for public web search") from exc
    result = search_public_web(image_bytes)
    result.setdefault("searched_at", datetime.now(timezone.utc).isoformat())
    record.provider_results = result
    record.filters = {
        **record.filters,
        "public_web_consent": {
            "provider": "google_cloud_vision_web_detection",
            "granted_at": datetime.now(timezone.utc).isoformat(),
        },
    }
    uploaded.result = {
        **uploaded.result,
        "similarity": {
            **uploaded.result.get("similarity", {}),
            "public_search": result,
        },
    }
    db.commit()
    return result

@app.get("/api/v1/search/{search_id}/results", response_model=SearchResultsOut)
def visual_search_results(
    search_id: uuid.UUID,
    source: str = Query("all", pattern="^(all|authorized_collection|public_web)$"),
    match_category: str | None = None,
    platform: str | None = Query(None, max_length=120),
    discovered_from: date | None = None,
    discovered_to: date | None = None,
    score_min: float | None = Query(None, ge=0, le=100),
    score_max: float | None = Query(None, ge=0, le=100),
    sort: str = Query("highest_similarity", pattern="^(highest_similarity|newest|source)$"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    if score_min is not None and score_max is not None and score_min > score_max:
        raise HTTPException(422, "score_min must not be greater than score_max")
    if discovered_from and discovered_to and discovered_from > discovered_to:
        raise HTTPException(422, "discovered_from must not be after discovered_to")
    valid_categories = {
        "exact_or_near_exact", "high_visual_similarity", "partial_or_cropped_match",
        "possible_related_image", "text_only_or_keyword_related",
    }
    if match_category and match_category not in valid_categories:
        raise HTTPException(422, "Unsupported match_category")
    items = _search_result_items(db, record)
    if source != "all":
        items = [item for item in items if item["source_type"] == source]
    if match_category:
        items = [item for item in items if item["match_category"] == match_category]
    if platform:
        needle = platform.casefold()
        items = [
            item for item in items
            if needle in str(item["platform"]).casefold()
            or needle in str(item.get("provider") or "").casefold()
            or needle in str(item.get("collection_id") or "").casefold()
        ]
    if score_min is not None or score_max is not None:
        items = [
            item for item in items
            if item["similarity_score"] is not None
            and (score_min is None or item["similarity_score"] >= score_min)
            and (score_max is None or item["similarity_score"] <= score_max)
        ]
    if discovered_from or discovered_to:
        def in_discovery_range(item: dict) -> bool:
            try:
                discovered = datetime.fromisoformat(item["discovered_at"].replace("Z", "+00:00")).date()
            except (AttributeError, ValueError):
                return False
            return not ((discovered_from and discovered < discovered_from) or
                        (discovered_to and discovered > discovered_to))
        items = [item for item in items if in_discovery_range(item)]
    if sort == "highest_similarity":
        items.sort(key=lambda item: item["similarity_score"] if item["similarity_score"] is not None else -1, reverse=True)
    elif sort == "newest":
        items.sort(key=lambda item: item["discovered_at"] or "", reverse=True)
    else:
        items.sort(key=lambda item: (item["platform"] or "").casefold())
    total = len(items)
    return {"search_id": record.id, "status": record.status, "items": items[offset:offset + limit],
        "providers": record.provider_results,
        "pagination": {"total": total, "limit": limit, "offset": offset},
        "coverage": _search_coverage(record)}

@app.get("/api/v1/history", response_model=SearchHistoryOut)
def search_history(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = db.query(VisualSearch).filter_by(user_id=user.id, deleted_at=None)
    total = query.count()
    records = query.order_by(VisualSearch.created_at.desc()).offset(offset).limit(limit).all()
    items = [{
        "id": str(record.id),
        "uploaded_image_id": str(record.uploaded_image_id),
        "filename": record.uploaded_image.filename if record.uploaded_image else None,
        "status": record.status,
        "result_count": record.result_count + len((record.provider_results or {}).get("items", [])),
        "created_at": record.created_at,
        "coverage": _search_coverage(record),
    } for record in records]
    return {"items": items, "pagination": {"total": total, "limit": limit, "offset": offset}}

@app.post("/api/v1/results/{result_id}/save", status_code=201, response_model=SaveSearchResultOut)
def save_search_result(result_id: str, body: SaveSearchResultRequest, response: Response,
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    record = db.query(VisualSearch).filter_by(id=body.search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    result = next((item for item in _search_result_items(db, record) if item["id"] == result_id), None)
    if result is None:
        raise HTTPException(404, "Search result not found")
    saved = db.query(SavedSearchResult).filter_by(
        user_id=user.id, search_id=record.id, result_key=result_id,
    ).first()
    if saved:
        response.status_code = 200
        return {"id": str(saved.id), "status": "already_saved"}
    saved = SavedSearchResult(
        user_id=user.id, search_id=record.id, result_key=result_id,
        result_type=result["source_type"], result_data=result,
    )
    db.add(saved)
    db.commit()
    db.refresh(saved)
    return {"id": str(saved.id), "status": "saved", "result": saved.result_data}

@app.get("/api/v1/results/saved", response_model=SavedSearchResultsOut)
def saved_search_results(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = db.query(SavedSearchResult).filter_by(user_id=user.id)
    total = query.count()
    saved = query.order_by(SavedSearchResult.created_at.desc()).offset(offset).limit(limit).all()
    return {"items": [
        {"id": str(item.id), "search_id": str(item.search_id), "result_key": item.result_key,
         "result_type": item.result_type, "saved_at": item.created_at, "result": item.result_data}
        for item in saved
    ], "pagination": {"total": total, "limit": limit, "offset": offset}}

@app.delete("/api/v1/results/saved/{saved_id}")
def delete_saved_search_result(saved_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    saved = db.query(SavedSearchResult).filter_by(id=saved_id, user_id=user.id).first()
    if not saved:
        raise HTTPException(404, "Saved result not found")
    db.delete(saved)
    db.commit()
    return {"status": "deleted"}

@app.get("/api/v1/search/{search_id}/report", response_model=SearchReportOut)
def get_search_report(search_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    uploaded = owned_analysis(record.uploaded_image_id, user, db)
    return {
        "search_id": str(record.id),
        "filename": uploaded.filename,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "image": {
            "format": uploaded.result.get("format"),
            "dimensions": uploaded.result.get("dimensions"),
            "sha256": uploaded.sha256,
            "phash": uploaded.phash,
        },
        "status": record.status,
        "results": [{key: value for key, value in item.items() if key != "thumbnail"} for item in _search_result_items(db, record)],
        "coverage": _search_coverage(record),
        "limitations": [
            "Similarity scores are review signals and are not probabilities of identity, ownership, authenticity, or provenance.",
            "Public web results are provider-reported leads and are not independently verified by TrustLens.",
        ],
    }

def _csv_safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + text
    return text

def _safe_report_link(value):
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        parsed_url = urlsplit(value)
        if (
            parsed_url.scheme in {"http", "https"}
            and parsed_url.hostname
            and not parsed_url.username
            and not parsed_url.password
        ):
            return value
    except ValueError:
        pass
    return None

@app.get("/api/v1/search/{search_id}/results.csv")
def export_search_results_csv(
    search_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    coverage = _search_coverage(record)
    items = _search_result_items(db, record)
    providers_searched = [
        item["id"] for item in coverage["providers"] if item["searched"]
    ]
    if coverage["authorized_collection_search"]["searched"]:
        providers_searched.append("authorized_collection")
    providers_not_searched = [
        f'{item["id"]}: {item["status"]}'
        for item in coverage["providers"] if not item["searched"]
    ]
    fieldnames = [
        "search_id", "search_date", "search_status", "providers_searched",
        "providers_not_searched", "result_id", "source_type", "platform",
        "provider", "publisher_name", "title", "source_url", "original_source_url",
        "similarity_score", "score_kind", "match_category", "match_method",
        "evidence", "verification_status", "discovered_at", "search_note",
    ]
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\r\n")
    writer.writeheader()
    rows = items or [{}]
    for item in rows:
        row = {
            "search_id": str(record.id),
            "search_date": record.created_at.isoformat() if record.created_at else "",
            "search_status": record.status,
            "providers_searched": "; ".join(providers_searched),
            "providers_not_searched": "; ".join(providers_not_searched),
            "search_note": (
                "No matches found among the sources actually searched."
                if not items and providers_searched
                else "No results were returned; no sources were successfully searched."
                if not items
                else ""
            ),
            "result_id": item.get("id"),
            "source_type": item.get("source_type"),
            "platform": item.get("platform"),
            "provider": item.get("provider"),
            "publisher_name": item.get("publisher_name"),
            "title": item.get("title"),
            "source_url": item.get("source_url"),
            "original_source_url": item.get("original_source_url"),
            "similarity_score": item.get("similarity_score"),
            "score_kind": item.get("score_kind"),
            "match_category": item.get("match_category"),
            "match_method": item.get("match_method"),
            "evidence": item.get("evidence"),
            "verification_status": item.get("verification_status"),
            "discovered_at": item.get("discovered_at"),
        }
        row["evidence"] = json.dumps(row["evidence"] or {}, ensure_ascii=True)
        writer.writerow({
            key: _csv_safe_cell(row.get(key))
            for key in fieldnames
        })
    filename = f"trustlens-search-{record.id}.csv"
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.get("/api/v1/search/{search_id}/report.pdf")
def export_search_report_pdf(
    search_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    uploaded = owned_analysis(record.uploaded_image_id, user, db)
    items = _search_result_items(db, record)
    coverage = _search_coverage(record)
    searched_any_source = bool(coverage["providers_searched"]) or coverage["authorized_collection_search"]["searched"]
    output = BytesIO()
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.utils import ImageReader

    pdf = canvas.Canvas(output, pagesize=letter, pageCompression=0)
    page_width, page_height = letter
    left = 48
    right = page_width - 48

    def page_header():
        pdf.setFillColor(colors.HexColor("#183b5b"))
        pdf.setFont("Helvetica-Bold", 15)
        pdf.drawString(left, page_height - 42, "TRUSTLENS AI | Search report")
        pdf.setStrokeColor(colors.HexColor("#dbe5ed"))
        pdf.line(left, page_height - 52, right, page_height - 52)
        pdf.setFillColor(colors.black)
        return page_height - 72

    y = page_header()

    def add_text(value, bold=False, link=None, indent=0):
        nonlocal y
        text = str(value or "").encode("latin-1", "replace").decode("latin-1")
        lines = textwrap.wrap(text, width=92, break_long_words=True) or [""]
        for line_index, line in enumerate(lines):
            if y < 54:
                pdf.showPage()
                y = page_header()
            pdf.setFont("Helvetica-Bold" if bold else "Helvetica", 9)
            pdf.drawString(left + indent, y, line)
            if link and line_index == 0:
                pdf.linkURL(link, (left + indent, y - 2, right, y + 10), relative=0, thickness=0)
            y -= 13

    def add_section(title):
        nonlocal y
        y -= 5
        if y < 70:
            pdf.showPage()
            y = page_header()
        pdf.setFillColor(colors.HexColor("#245d8c"))
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(left, y, title)
        pdf.setFillColor(colors.black)
        y -= 18

    add_text("Public Image Footprint Search", bold=True)
    add_text(f"Search ID: {record.id}")
    add_text(f"Search date: {record.created_at.isoformat() if record.created_at else 'Unknown'}")
    add_text(f"Uploaded file: {uploaded.filename}")
    add_text(f"Search status: {record.status}")

    upload_root = Path(settings.upload_dir).resolve()
    image_path = Path(uploaded.image_path).resolve()
    try:
        image_path.relative_to(upload_root)
        preview_is_available = image_path.is_file()
    except ValueError:
        preview_is_available = False
    if preview_is_available:
        try:
            with Image.open(image_path) as preview:
                preview.thumbnail((260, 160))
                preview_buffer = BytesIO()
                preview.convert("RGB").save(preview_buffer, format="JPEG")
                preview_buffer.seek(0)
                if y < 210:
                    pdf.showPage()
                    y = page_header()
                pdf.drawImage(
                    ImageReader(preview_buffer),
                    left,
                    y - 164,
                    width=260,
                    height=154,
                    preserveAspectRatio=True,
                    anchor="c",
                )
                y -= 174
        except (OSError, ValueError):
            add_text("Uploaded image preview is unavailable.")
    else:
        add_text("Uploaded image preview is unavailable or no longer retained.")

    add_section("Search coverage")
    for provider in coverage["providers"]:
        status = "successfully searched" if provider["searched"] else provider["status"]
        provider_name = (
            "Google Cloud Vision Web Detection"
            if provider["id"] == "google_cloud_vision_web_detection"
            else provider["id"].replace("_", " ").title()
        )
        add_text(f"{provider_name}: {status}", indent=8)
    local = coverage["authorized_collection_search"]
    add_text(f'Authorized collections: {local["status"]}', indent=8)
    for limitation in coverage["limitations"]:
        add_text(f"Limitation: {limitation}", indent=8)

    add_section("Results")
    if not items:
        add_text(
            "No matches were found among the sources actually searched."
            if searched_any_source
            else "No results were returned because no source was successfully searched."
        )
    category_labels = {
        "exact_or_near_exact": "Exact or near-exact match",
        "high_visual_similarity": "High visual similarity",
        "partial_or_cropped_match": "Partial or cropped match",
        "possible_related_image": "Possible related image",
        "text_only_or_keyword_related": "Text or keyword match",
    }
    for index, item in enumerate(items, start=1):
        add_text(f'{index}. {item.get("title") or item.get("platform") or "Untitled result"}', bold=True)
        add_text(f'Source: {item.get("platform") or item.get("provider") or "Unknown"}', indent=8)
        add_text(f'Publisher/account: {item.get("publisher_name") or "Not provided"}', indent=8)
        category = item.get("match_category")
        add_text(f'Match category: {category_labels.get(category, category or "Not classified")}', indent=8)
        score_kind = item.get("score_kind")
        score = item.get("similarity_score")
        if score_kind == "heuristic_visual_score" and score is not None:
            score_description = f"Heuristic review score: {score}/100; not a probability"
        elif score_kind == "normalized_cosine_scale" and score is not None:
            score_description = f"Normalized cosine similarity: {score}; not a probability"
        else:
            score_description = "Similarity score: Not independently calculated"
        add_text(score_description, indent=8)
        add_text(f'Matching method: {item.get("match_method") or "Not provided"}', indent=8)
        evidence = json.dumps(item.get("evidence") or {}, ensure_ascii=True)
        if evidence != "{}":
            add_text(f"Evidence: {evidence[:900]}", indent=8)
        source_url = item.get("source_url")
        if source_url:
            add_text(f"Public source link: {source_url}", indent=8, link=_safe_report_link(source_url))
        original_url = item.get("original_source_url")
        if original_url and original_url != source_url:
            add_text(f"Original image link: {original_url}", indent=8, link=_safe_report_link(original_url))
        add_text(f'Verification: {item.get("verification_status") or "Not verified"}', indent=8)
        add_text(f'Discovered: {item.get("discovered_at") or "Unknown"}', indent=8)
        y -= 8

    add_section("Important limitations")
    add_text(
        "Similarity scores are heuristic review signals, not probabilities of identity, "
        "ownership, authenticity, or provenance."
    )
    add_text(
        "Provider-reported public-web matches are leads and are not independently verified "
        "by TrustLens AI. A matching result does not establish that it is the same original file."
    )
    add_text(
        "Only providers explicitly listed as successfully searched were queried. Coverage is "
        "not exhaustive; this system does not identify people or search private accounts."
    )
    pdf.save()
    output.seek(0)
    filename = f"trustlens-search-{record.id}.pdf"
    return Response(
        output.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.delete("/api/v1/search/{search_id}")
def delete_visual_search(search_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    record = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
    if not record:
        raise HTTPException(404, "Search not found")
    record.deleted_at = datetime.now(timezone.utc); record.query_embedding = None
    record.filters = {}; record.provider_results = {}
    db.query(SavedSearchResult).filter_by(search_id=record.id).delete(synchronize_session=False)
    db.query(ImageMatch).filter_by(search_id=record.id).delete(synchronize_session=False)
    db.query(GeneratedReport).filter_by(search_id=record.id).delete(synchronize_session=False)
    db.query(Notification).filter_by(user_id=user.id, reference_id=record.id).delete(synchronize_session=False)
    uploaded = db.get(Analysis, record.uploaded_image_id)
    if uploaded and uploaded.result.get("similarity", {}).get("search_id") == str(record.id):
        uploaded.result = {**uploaded.result, "similarity": {"status": "history_deleted", "matches": [], "message": "Search history was deleted by the account owner."}}
    db.add(AuditLog(subject_user_id=user.id, action="user_search_deleted", target_type="visual_search", target_id=record.id, details={}))
    db.commit()
    return {"status": "deleted"}

@app.post("/api/v1/forensics/analyze", status_code=201)
def create_forensic_analysis(body: ForensicRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    uploaded = owned_analysis(body.uploaded_image_id, user, db)
    record = ForensicAnalysis(user_id=user.id, uploaded_image_id=uploaded.id, status="complete",
        findings={key: value for key, value in uploaded.result.items() if key not in {"similarity", "thumbnail"}})
    db.add(record); db.commit(); db.refresh(record)
    db.add(Notification(user_id=user.id, kind="forensics_completed", title="Image forensics complete", message="Your descriptive image signals are ready.", reference_id=record.id)); db.commit()
    return {"id": record.id, "status": record.status, "findings": record.findings}

@app.get("/api/v1/forensics/{analysis_id}")
def get_forensic_analysis(analysis_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    record = db.query(ForensicAnalysis).filter_by(id=analysis_id, user_id=user.id).first()
    if not record:
        raise HTTPException(404, "Forensic analysis not found")
    return {"id": record.id, "status": record.status, "findings": record.findings, "created_at": record.created_at}

@app.post("/api/analyses/{id}/search", status_code=201)
def search_saved_analysis(id: uuid.UUID, filters: SearchIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if filters.date_from and filters.date_to and filters.date_from > filters.date_to:
        raise HTTPException(422, "date_from must not be after date_to")
    row = owned_analysis(id, user, db)
    from .vector_search import search as visual_search
    try:
        with Image.open(row.image_path) as image:
            result = visual_search(image, collection=filters.collection, image_type=filters.image_type, date_from=filters.date_from.isoformat() if filters.date_from else None, date_to=filters.date_to.isoformat() if filters.date_to else None, threshold=filters.threshold, limit=filters.limit)
    except Exception as exc:
        raise HTTPException(503, "Authorized collection search is configured but the embedding model is unavailable") from exc
    row.result = {**row.result, "similarity": result}
    db.commit()
    return {"id": row.id, "similarity": result}

@app.get("/api/v1/reports/images/{id}/download")
@app.get("/api/analyses/{id}/report.pdf", include_in_schema=False)
def report_pdf(id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = owned_analysis(id, user, db); out = BytesIO(); pdf = canvas.Canvas(out); y = 800
    result = row.result
    sim = result.get("similarity", {})
    meta = result.get("metadata", {})
    verification = db.query(VerificationRequest).filter_by(user_id=user.id).order_by(VerificationRequest.created_at.desc()).first()
    from reportlab.lib.colors import HexColor
    def page_header():
        pdf.setFillColor(HexColor("#0B1220")); pdf.rect(0, 746, 612, 96, fill=1, stroke=0)
        pdf.setFillColor(HexColor("#FFFFFF")); pdf.setFont("Helvetica-Bold", 18); pdf.drawString(46, 803, "TRUSTLENS AI")
        pdf.setFillColor(HexColor("#9DB5FF")); pdf.setFont("Helvetica", 9); pdf.drawString(46, 784, "IMAGE INTELLIGENCE REPORT")
        pdf.setFillColor(HexColor("#94A3B8")); pdf.setFont("Helvetica", 8); pdf.drawRightString(565, 784, f"REPORT TL-{str(row.id)[:8].upper()}")
        pdf.setFillColor(HexColor("#172033")); pdf.setFont("Helvetica", 9)
    page_header(); y = 724
    lines = [
        f"Analysis timestamp: {row.created_at}", "",
        "UPLOADED IMAGE", f"File: {row.filename}", f"Format: {result.get('format')}",
        f"File size: {result.get('file_size_bytes')} bytes", f"Dimensions: {result['dimensions']['width']} x {result['dimensions']['height']} pixels",
        f"Resolution: {result.get('resolution_megapixels')} megapixels", f"SHA-256: {row.sha256}", f"Perceptual hash: {row.phash}", "",
        "METADATA AND IMAGE SIGNALS", f"EXIF fields: {meta.get('exif_fields', 0)}", f"Captured timestamp: {meta.get('captured_at') or 'Not available'}",
        f"Camera make / model: {meta.get('camera_make') or 'Not available'} / {meta.get('camera_model') or 'Not available'}",
        f"Software metadata: {meta.get('software') or 'Not available'}", f"Mean RGB: {result.get('color_distribution', {}).get('mean_rgb')}",
        f"Metadata inconsistencies: {meta.get('inconsistencies') or 'None detected by these limited checks'}",
        f"Edge density: {result.get('signals', {}).get('edge_density')}", f"JPEG quantization tables: {result.get('signals', {}).get('jpeg_quantization_tables')}", "",
        "VISUAL SIMILARITY", f"Search status: {sim.get('status', 'not_configured')}", f"Model: {sim.get('model', 'Not run')}",
        f"Results returned: {len(sim.get('matches', []))}",
    ]
    for match in sim.get("matches", []):
        lines.extend([
            f"Match {match.get('collection_id')} | category {match.get('match_category', 'not classified')}",
            f"Heuristic review score: {match.get('combined_score', match.get('score_percent'))} / 100 (not a probability)",
            f"Cosine: {match.get('score')} | pHash evidence: {match.get('evidence', {}).get('perceptual_hash_hamming_distance', 'not available')}",
            f"Source: {match.get('source_reference')}",
            str(match.get("explanation", "")),
        ])
    public_search = sim.get("public_search", {})
    lines.extend(["", "PUBLIC WEB FOOTPRINT", f"Provider: {public_search.get('provider', 'Not searched')}",
                  f"Search status: {public_search.get('status', 'not_configured')}",
                  f"Public pages returned: {len(public_search.get('items', []))}"])
    for item in public_search.get("items", []):
        lines.extend([f"{item.get('match_type', 'provider')} match: {item.get('page_title') or 'Untitled page'}",
                      f"Source page: {item.get('source_url')}"])
    lines.extend(["", "VOLUNTARY VERIFICATION", f"Latest request status: {verification.status if verification else 'No request'}", "", "LIMITATIONS AND GUIDANCE", result.get("authenticity", {}).get("message", "Image signals are descriptive."), "Visual similarity does not establish shared identity or common origin.", "Public web results are provider-reported leads, not proof of identity, ownership, authenticity, or provenance.", "Metadata may be absent or altered. Statistics can have false positives and do not prove manipulation.", "Authenticity confidence is not assessed. No AI-generated-image determination is made.", "Recommended action: review source context and evidence manually; visual similarity alone is not identity evidence.", "This report does not identify people or search personal profiles."])
    for line in lines:
        safe = line.encode("latin-1", "replace").decode("latin-1")
        if line in {"UPLOADED IMAGE", "METADATA AND IMAGE SIGNALS", "VISUAL SIMILARITY", "PUBLIC WEB FOOTPRINT", "VOLUNTARY VERIFICATION", "LIMITATIONS AND GUIDANCE"}:
            y -= 5; pdf.setFillColor(HexColor("#315DE0")); pdf.setFont("Helvetica-Bold", 10)
        else:
            pdf.setFillColor(HexColor("#334155")); pdf.setFont("Helvetica", 8)
        while len(safe) > 105:
            pdf.drawString(48, y, safe[:105]); y -= 15; safe = safe[105:]
        pdf.drawString(48, y, safe[:105]); y -= 17
        if y < 55:
            pdf.showPage(); page_header(); y = 724
    pdf.save(); out.seek(0)
    latest_search = db.query(VisualSearch).filter_by(uploaded_image_id=row.id, deleted_at=None).order_by(VisualSearch.created_at.desc()).first()
    latest_forensic = db.query(ForensicAnalysis).filter_by(uploaded_image_id=row.id).order_by(ForensicAnalysis.created_at.desc()).first()
    db.add(GeneratedReport(user_id=user.id, search_id=latest_search.id if latest_search else None,
                           forensic_analysis_id=latest_forensic.id if latest_forensic else None,
                           report_data={"uploaded_image_id": str(row.id), "filename": row.filename, "search": sim, "forensics": result, "generated_at": str(row.created_at)})); db.commit()
    return StreamingResponse(out, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="trustlens-report-{id}.pdf"'})

@app.post("/api/v1/reports/generate", status_code=201)
def generate_report(body: ReportGenerateRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if bool(body.search_id) == bool(body.forensic_analysis_id):
        raise HTTPException(422, "Provide exactly one search_id or forensic_analysis_id")
    data: dict
    search_id = body.search_id
    forensic_id = body.forensic_analysis_id
    if search_id:
        search = db.query(VisualSearch).filter_by(id=search_id, user_id=user.id, deleted_at=None).first()
        if not search:
            raise HTTPException(404, "Search not found")
        uploaded = owned_analysis(search.uploaded_image_id, user, db)
        matches = db.query(ImageMatch, ImageEmbedding, ImageCollection).join(ImageEmbedding, ImageMatch.embedding_id == ImageEmbedding.id).join(ImageCollection, ImageEmbedding.collection_id == ImageCollection.id).filter(ImageMatch.search_id == search.id).order_by(ImageMatch.cosine_score.desc()).all()
        data = {
            "uploaded_image_id": str(uploaded.id),
            "filename": uploaded.filename,
            "image": {
                "format": uploaded.result.get("format"),
                "dimensions": uploaded.result.get("dimensions"),
                "sha256": uploaded.sha256,
                "phash": uploaded.phash,
            },
            "search": {
                "status": search.status,
                "filters": search.filters,
                "matches": [{
                    "score": match.cosine_score,
                    "normalized_score": match.normalized_score,
                    "combined_score": match.combined_score,
                    "match_category": match.match_category,
                    "evidence": match.evidence,
                    "collection_id": collection.slug,
                    "source_reference": embedding.source_reference,
                    "explanation": match.explanation,
                } for match, embedding, collection in matches],
                "public_results": search.provider_results,
                "coverage": _search_coverage(search),
            },
            "forensics": uploaded.result,
            "limitations": "Visual similarity is not identity or provenance. Heuristic scores are not probabilities. Public web matches are provider-reported leads, not proof of identity, ownership, authenticity, or provenance. Forensic indicators are descriptive and may have false positives.",
        }
    else:
        forensic = db.query(ForensicAnalysis).filter_by(id=forensic_id, user_id=user.id).first()
        if not forensic:
            raise HTTPException(404, "Forensic analysis not found")
        uploaded = owned_analysis(forensic.uploaded_image_id, user, db)
        data = {"uploaded_image_id": str(uploaded.id), "filename": uploaded.filename, "forensics": forensic.findings, "limitations": "Forensic indicators are descriptive and may have false positives."}
    report = GeneratedReport(user_id=user.id, search_id=search_id, forensic_analysis_id=forensic_id, report_data=data)
    db.add(report); db.flush()
    db.add(Notification(user_id=user.id, kind="report_generated", title="Report generated", message="Your image intelligence report is ready to download.", reference_id=report.id))
    db.commit(); db.refresh(report)
    return {"id": report.id, "status": report.status, "created_at": report.created_at}

@app.get("/api/v1/reports")
def list_generated_reports(limit: int = 25, offset: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    limit = max(1, min(limit, 100)); offset = max(0, offset)
    query = db.query(GeneratedReport).filter_by(user_id=user.id, deleted_at=None)
    total = query.count(); rows = query.order_by(GeneratedReport.created_at.desc()).offset(offset).limit(limit).all()
    return {"items": [{"id": r.id, "status": r.status, "created_at": r.created_at, "filename": r.report_data.get("filename")} for r in rows], "pagination": {"total": total, "limit": limit, "offset": offset}}

@app.get("/api/v1/reports/{report_id}")
def get_generated_report(report_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.query(GeneratedReport).filter_by(id=report_id, user_id=user.id, deleted_at=None).first()
    if not row:
        raise HTTPException(404, "Report not found")
    return {"id": row.id, "status": row.status, "created_at": row.created_at, "report": row.report_data}

@app.get("/api/v1/reports/{report_id}/download")
def download_generated_report(report_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.query(GeneratedReport).filter_by(id=report_id, user_id=user.id, deleted_at=None).first()
    if not row:
        raise HTTPException(404, "Report not found")
    output = BytesIO(); pdf = canvas.Canvas(output); pdf.setFillColorRGB(.04, .07, .13); pdf.rect(0, 746, 612, 96, fill=1, stroke=0)
    pdf.setFillColorRGB(1, 1, 1); pdf.setFont("Helvetica-Bold", 18); pdf.drawString(46, 803, "TRUSTLENS AI")
    pdf.setFont("Helvetica", 9); pdf.drawString(46, 784, f"IMAGE INTELLIGENCE REPORT | {row.id}")
    y = 720; pdf.setFillColorRGB(.12, .16, .23); pdf.setFont("Helvetica", 9)
    for key, value in row.report_data.items():
        safe = f"{key.replace('_', ' ').title()}: {value}".encode("latin-1", "replace").decode("latin-1")
        while len(safe) > 100:
            pdf.drawString(48, y, safe[:100]); y -= 15; safe = safe[100:]
        pdf.drawString(48, y, safe); y -= 18
        if y < 55:
            pdf.showPage(); y = 780; pdf.setFont("Helvetica", 9)
    pdf.save(); output.seek(0)
    return StreamingResponse(output, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="trustlens-report-{row.id}.pdf"'})

@app.post("/api/verification-requests", status_code=201)
@app.post("/api/v1/verification", status_code=201)
async def verify_request(statement: str = Form(..., min_length=10, max_length=2000), consent: bool = Form(...),
                         ownership_confirmed: bool = Form(...), profile_name: str | None = Form(None, max_length=160),
                         profile_url: str | None = Form(None, max_length=1000), image: UploadFile = File(...),
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not consent or not ownership_confirmed:
        raise HTTPException(400, "Explicit consent and profile ownership confirmation are required")
    if image.content_type not in ALLOWED:
        raise HTTPException(415, "Verification image must be JPEG, PNG, or WebP")
    data = await image.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Image exceeds {settings.max_upload_mb} MB")
    try:
        scan_status = scan_bytes(data)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    if scan_status == "infected":
        raise HTTPException(422, "Verification image was rejected by the malware scanner")
    try:
        image_result = inspect_image(data)
    except Exception:
        raise HTTPException(400, "Verification image could not be decoded")
    expected = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[image.content_type]
    if image_result["format"] != expected:
        raise HTTPException(415, "Image content does not match its declared file type")
    image_path = Path(settings.upload_dir) / f"{uuid.uuid4().hex}.verify"
    image_path.write_bytes(data)
    row = VerificationRequest(user_id=user.id, statement=statement, consent=True, profile_name=profile_name,
                              profile_url=profile_url, ownership_confirmed=True, verification_image_path=str(image_path))
    db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, "status": row.status, "message": "Request recorded for voluntary review. No verification claim has been made."}

@app.get("/api/v1/verification")
@app.get("/api/verification-requests", include_in_schema=False)
def my_verifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(VerificationRequest).filter_by(user_id=user.id).order_by(VerificationRequest.created_at.desc()).limit(100)
    return [{"id": r.id, "profile_name": r.profile_name, "status": r.status, "reviewer_note": r.reviewer_note, "created_at": r.created_at} for r in rows]

@app.get("/api/v1/verification/{request_id}")
def verification_detail(request_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.query(VerificationRequest).filter_by(id=request_id, user_id=user.id).first()
    if not row:
        raise HTTPException(404, "Verification request not found")
    return {"id": row.id, "profile_name": row.profile_name, "status": row.status, "reviewer_note": row.reviewer_note, "created_at": row.created_at}

@app.post("/api/v1/impersonation-reports", status_code=201)
@app.post("/api/reports", status_code=201, include_in_schema=False)
def report_issue(body: ReportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.analysis_id is not None:
        owned_analysis(body.analysis_id, user, db)
    row = UserReport(user_id=user.id, uploaded_image_id=body.analysis_id, description=body.description,
                     suspected_profile_url=body.suspected_profile_url, public_image_reference=body.public_image_reference,
                     supporting_evidence=body.supporting_evidence)
    db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, "status": row.status}

@app.get("/api/reports")
@app.get("/api/v1/impersonation-reports")
def my_reports(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(UserReport).filter_by(user_id=user.id).order_by(UserReport.created_at.desc()).limit(100)
    return [{"id": r.id, "analysis_id": r.uploaded_image_id, "status": r.status, "description": r.description, "reviewer_note": r.reviewer_note, "created_at": r.created_at} for r in rows]

@app.get("/api/admin/summary")
@app.get("/api/v1/admin/summary")
def admin_summary(admin: User = Depends(require_moderator), db: Session = Depends(get_db)):
    from .vector_search import configured
    return {
        "users": db.query(func.count(User.id)).scalar() or 0,
        "active_users": db.query(func.count(User.id)).filter(User.status == "active").scalar() or 0,
        "analyses": db.query(func.count(Analysis.id)).scalar() or 0,
        "failed_searches": db.query(func.count(VisualSearch.id)).filter(VisualSearch.status == "failed").scalar() or 0,
        "pending_verifications": db.query(func.count(VerificationRequest.id)).filter(VerificationRequest.status == "pending").scalar() or 0,
        "open_reports": db.query(func.count(UserReport.id)).filter(UserReport.status.in_(["submitted", "pending", "in_review", "needs_evidence", "disputed"])).scalar() or 0,
        "authorized_index_configured": configured(),
    }

@app.get("/api/v1/admin/system-health")
def admin_system_health(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from sqlalchemy import text
    from .vector_search import configured
    db.execute(text("SELECT 1"))
    redis_status = "not_configured"
    try:
        import redis
        connection = redis.Redis.from_url(settings.celery_broker_url, socket_connect_timeout=2)
        connection.ping(); redis_status = "ok"
    except Exception:
        redis_status = "unavailable"
    return {"database": "ok", "redis": redis_status, "authorized_index": "ready" if configured() else "not_configured",
            "async_search_enabled": settings.async_search_enabled}

@app.get("/api/admin/verification-requests")
@app.get("/api/v1/admin/verification-requests")
def admin_verifications(admin: User = Depends(require_moderator), db: Session = Depends(get_db)):
    rows = db.query(VerificationRequest).order_by(VerificationRequest.created_at.desc()).limit(500).all()
    import base64
    response = []
    for r in rows:
        preview = None
        if r.verification_image_path and Path(r.verification_image_path).is_file():
            try:
                from io import BytesIO
                image = Image.open(r.verification_image_path); image.thumbnail((360, 360)); data = BytesIO(); image.convert("RGB").save(data, format="JPEG", quality=72)
                preview = "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode("ascii")
            except Exception:
                pass
        response.append({"id": r.id, "user_id": r.user_id, "profile_name": r.profile_name, "profile_url": r.profile_url,
                         "statement": r.statement, "ownership_confirmed": r.ownership_confirmed, "status": r.status,
                         "image_preview": preview, "created_at": r.created_at})
    return response

@app.get("/api/admin/reports")
@app.get("/api/v1/admin/reports")
def admin_reports(admin: User = Depends(require_moderator), db: Session = Depends(get_db)):
    rows = db.query(UserReport).order_by(UserReport.created_at.desc()).limit(500).all()
    return [{"id": r.id, "user_id": r.user_id, "analysis_id": r.uploaded_image_id, "description": r.description,
             "suspected_profile_url": r.suspected_profile_url, "public_image_reference": r.public_image_reference,
             "supporting_evidence": r.supporting_evidence, "status": r.status, "created_at": r.created_at} for r in rows]

@app.patch("/api/admin/verification-requests/{id}")
@app.patch("/api/v1/admin/verification-requests/{id}")
def review_verification(id: uuid.UUID, body: ReviewIn, moderator: User = Depends(require_moderator), db: Session = Depends(get_db)):
    allowed = {"pending", "verified", "rejected", "requires_additional_information"}
    if body.status not in allowed:
        raise HTTPException(422, "Unsupported verification status")
    row = db.get(VerificationRequest, id)
    if not row:
        raise HTTPException(404, "Verification request not found")
    previous = row.status; row.status = body.status; row.reviewer_note = body.note
    db.add(Notification(user_id=row.user_id, kind="verification_updated", title="Verification request updated", message=f"Your voluntary verification request is now {body.status.replace('_', ' ')}.", reference_id=row.id))
    db.add(AdminAudit(admin_user_id=moderator.id, action="verification_status_changed", target_type="verification_request", target_id=id, details={"from": previous, "to": body.status, "note": body.note}))
    db.commit()
    return {"id": id, "status": row.status}

@app.patch("/api/admin/reports/{id}")
@app.patch("/api/v1/admin/reports/{id}")
def review_report(id: uuid.UUID, body: ReviewIn, moderator: User = Depends(require_moderator), db: Session = Depends(get_db)):
    allowed = {"pending", "in_review", "needs_evidence", "approved", "rejected", "disputed", "resolved"}
    if body.status not in allowed:
        raise HTTPException(422, "Unsupported report status")
    row = db.get(UserReport, id)
    if not row:
        raise HTTPException(404, "Report not found")
    previous = row.status; row.status = body.status; row.reviewer_note = body.note
    db.add(Notification(user_id=row.user_id, kind="moderation_updated", title="Impersonation report updated", message=f"Your report status is now {body.status.replace('_', ' ')}.", reference_id=row.id))
    db.add(AdminAudit(admin_user_id=moderator.id, action="report_status_changed", target_type="report", target_id=id, details={"from": previous, "to": body.status, "note": body.note}))
    db.commit()
    return {"id": id, "status": row.status, "message": "Status recorded for human review; no fraud determination was made automatically."}

@app.get("/api/admin/users")
@app.get("/api/v1/admin/users")
def admin_users(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [{"id": u.id, "email": u.email, "role": u.role, "status": u.status, "created_at": u.created_at} for u in db.query(User).order_by(User.created_at.desc()).limit(500)]

@app.patch("/api/v1/admin/users/{user_id}")
def admin_update_user(user_id: uuid.UUID, body: AdminUserUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(User, user_id)
    if row is None:
        raise HTTPException(404, "User not found")
    if row.id == admin.id and (body.role != "admin" or body.status != "active"):
        raise HTTPException(400, "Administrators cannot remove their own access")
    previous = {"role": row.role, "status": row.status}
    row.role = body.role; row.status = body.status
    if row.status != "active":
        db.query(UserSession).filter_by(user_id=row.id, revoked_at=None).update({UserSession.revoked_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.add(AuditLog(admin_user_id=admin.id, subject_user_id=row.id, action="user_access_changed", target_type="user", target_id=row.id,
                    details={"from": previous, "to": {"role": row.role, "status": row.status}}))
    db.commit()
    return {"id": row.id, "role": row.role, "status": row.status}

@app.get("/api/admin/collections")
@app.get("/api/v1/admin/collections")
def admin_collections(admin: User = Depends(require_admin)):
    from .vector_search import configured, MANIFEST_PATH, MODEL, PRETRAINED
    if not configured():
        return {"status": "not_configured", "model": f"{MODEL}/{PRETRAINED}", "collections": []}
    import json
    assets = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))["assets"]
    from collections import defaultdict
    groups = defaultdict(list)
    for asset in assets:
        groups[asset["collection_id"]].append({"source_reference": asset["source_reference"], "authorization_status": asset["authorization_status"], "consent_reference": asset["consent_reference"]})
    return {"status": "ready", "model": f"{MODEL}/{PRETRAINED}", "collections": [{"collection_id": key, "count": len(value), "authorization_records": value} for key, value in groups.items()]}

@app.get("/api/admin/audit")
@app.get("/api/v1/admin/audit")
def admin_audit(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(AdminAudit).order_by(AdminAudit.created_at.desc()).limit(500)
    return [{"id": r.id, "admin_user_id": r.admin_user_id, "action": r.action, "target_type": r.target_type,
             "target_id": r.target_id, "details": r.details, "created_at": r.created_at} for r in rows]

@app.get("/api/v1/privacy/settings")
def privacy_settings(user: User = Depends(current_user), db: Session = Depends(get_db)):
    profile = db.query(UserProfile).filter_by(user_id=user.id).first()
    return {"retention_days": profile.retention_days if profile and profile.retention_days else settings.upload_retention_days,
            "default_retention_days": settings.upload_retention_days, "maximum_retention_days": 365}

@app.patch("/api/v1/privacy/settings")
def update_privacy_settings(body: RetentionUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    profile = db.query(UserProfile).filter_by(user_id=user.id).first()
    if profile is None:
        profile = UserProfile(user_id=user.id); db.add(profile)
    profile.retention_days = body.retention_days
    db.commit()
    return privacy_settings(user, db)

@app.get("/api/v1/privacy/export")
def export_personal_data(user: User = Depends(current_user), db: Session = Depends(get_db)):
    images = db.query(Analysis).filter_by(user_id=user.id, deleted_at=None).order_by(Analysis.created_at.desc()).all()
    searches = db.query(VisualSearch).filter_by(user_id=user.id, deleted_at=None).order_by(VisualSearch.created_at.desc()).all()
    verifications = db.query(VerificationRequest).filter_by(user_id=user.id).order_by(VerificationRequest.created_at.desc()).all()
    reports = db.query(UserReport).filter_by(user_id=user.id).order_by(UserReport.created_at.desc()).all()
    generated = db.query(GeneratedReport).filter_by(user_id=user.id, deleted_at=None).order_by(GeneratedReport.created_at.desc()).all()
    notifications = db.query(Notification).filter_by(user_id=user.id).order_by(Notification.created_at.desc()).all()
    return {"exported_at": datetime.now(timezone.utc), "account": {"id": user.id, "email": user.email, "role": user.role, "created_at": user.created_at},
            "images": [{"id": r.id, "filename": r.filename, "created_at": r.created_at, "status": r.status, "result": r.result} for r in images],
            "searches": [{"id": r.id, "uploaded_image_id": r.uploaded_image_id, "status": r.status, "filters": r.filters, "result_count": r.result_count, "provider_results": r.provider_results, "created_at": r.created_at} for r in searches],
            "verification_requests": [{"id": r.id, "profile_name": r.profile_name, "profile_url": r.profile_url, "statement": r.statement, "status": r.status, "created_at": r.created_at} for r in verifications],
            "impersonation_reports": [{"id": r.id, "description": r.description, "status": r.status, "created_at": r.created_at} for r in reports],
            "generated_reports": [{"id": r.id, "report_data": r.report_data, "created_at": r.created_at} for r in generated],
            "saved_search_results": [{"id": r.id, "search_id": r.search_id, "result_key": r.result_key, "result_type": r.result_type, "result_data": r.result_data, "created_at": r.created_at} for r in db.query(SavedSearchResult).filter_by(user_id=user.id).all()],
            "notifications": [{"id": r.id, "kind": r.kind, "title": r.title, "message": r.message, "is_read": r.is_read, "created_at": r.created_at} for r in notifications]}

@app.delete("/api/v1/privacy/search-history")
def delete_search_history(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(VisualSearch).filter_by(user_id=user.id, deleted_at=None).all()
    now = datetime.now(timezone.utc)
    for row in rows:
        row.deleted_at = now
        row.query_embedding = None
        row.filters = {}; row.provider_results = {}
        db.query(SavedSearchResult).filter_by(search_id=row.id).delete(synchronize_session=False)
        db.query(ImageMatch).filter_by(search_id=row.id).delete(synchronize_session=False)
        db.query(GeneratedReport).filter_by(search_id=row.id).delete(synchronize_session=False)
        db.query(Notification).filter_by(user_id=user.id, reference_id=row.id).delete(synchronize_session=False)
        uploaded = db.get(Analysis, row.uploaded_image_id)
        if uploaded and uploaded.result.get("similarity", {}).get("search_id") == str(row.id):
            uploaded.result = {**uploaded.result, "similarity": {"status": "history_deleted", "matches": [], "message": "Search history was deleted by the account owner."}}
    db.add(AuditLog(action="user_search_history_deleted", target_type="user", target_id=user.id, details={"count": len(rows)}))
    db.commit()
    return {"status": "deleted", "count": len(rows)}

@app.get("/api/v1/notifications")
def list_notifications(limit: int = 30, offset: int = 0, unread_only: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    limit = max(1, min(limit, 100)); offset = max(0, offset)
    query = db.query(Notification).filter_by(user_id=user.id)
    if unread_only:
        query = query.filter_by(is_read=False)
    total = query.count(); rows = query.order_by(Notification.created_at.desc()).offset(offset).limit(limit).all()
    return {"items": [{"id": r.id, "kind": r.kind, "title": r.title, "message": r.message, "reference_id": r.reference_id, "is_read": r.is_read, "created_at": r.created_at} for r in rows],
            "pagination": {"total": total, "limit": limit, "offset": offset}}

@app.patch("/api/v1/notifications/{notification_id}/read")
def mark_notification_read(notification_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.query(Notification).filter_by(id=notification_id, user_id=user.id).first()
    if not row:
        raise HTTPException(404, "Notification not found")
    row.is_read = True; row.read_at = datetime.now(timezone.utc); db.commit()
    return {"id": row.id, "is_read": row.is_read, "read_at": row.read_at}

@app.delete("/api/v1/privacy/account")
@app.delete("/api/v1/account/data")
def delete_account(body: DeleteAccountRequest, response: Response, refresh_token: str | None = Cookie(default=None, alias="trustlens_refresh"), user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(403, "Password confirmation failed")
    paths = [r.image_path for r in db.query(Analysis).filter_by(user_id=user.id).all()]
    paths += [r.verification_image_path for r in db.query(VerificationRequest).filter_by(user_id=user.id).all()]
    db.query(SavedSearchResult).filter_by(user_id=user.id).delete(synchronize_session=False)
    root = Path(settings.upload_dir).resolve()
    for value in paths:
        path = Path(value).resolve()
        if path.is_relative_to(root) and path.is_file():
            path.unlink()
    db.add(AuditLog(action="account_deleted", target_type="user", target_id=user.id, details={"method": "user_requested"}))
    db.delete(user); db.commit()
    response.delete_cookie("trustlens_refresh", path="/api/v1/auth", secure=settings.cookie_secure, httponly=True, samesite="lax")
    return {"status": "deleted"}
