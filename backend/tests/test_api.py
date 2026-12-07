import csv
from io import BytesIO, StringIO
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from PIL import Image

from app.config import Settings, settings
from app.db import SessionLocal
from app.models import Analysis
from app.retention import cleanup_expired


def test_production_requires_secure_refresh_cookies():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="COOKIE_SECURE must be enabled in production"):
        Settings(secret_key="x" * 32, app_environment="production", cookie_secure=False)
    assert Settings(secret_key="x" * 32, app_environment="development", cookie_secure=False).cookie_secure is False
    assert Settings(secret_key="x" * 32, app_environment="production", cookie_secure=True).cookie_secure is True


def test_image_statistics_downsample_large_images(monkeypatch):
    import app.analysis as analysis

    encoded = BytesIO()
    Image.new("RGB", (2048, 1536), (50, 100, 150)).save(encoded, format="PNG")
    original_cvt_color = analysis.cv2.cvtColor
    input_shapes = []

    def track_input(image, code):
        input_shapes.append(image.shape[:2])
        return original_cvt_color(image, code)

    monkeypatch.setattr(analysis.cv2, "cvtColor", track_input)
    result = analysis.inspect_image(encoded.getvalue())

    assert result["dimensions"] == {"width": 2048, "height": 1536}
    assert input_shapes
    assert max(max(shape) for shape in input_shapes) <= 1024


def _jpeg():
    buffer = BytesIO()
    Image.new("RGB", (64, 48), (40, 100, 160)).save(buffer, format="JPEG")
    return buffer.getvalue()

def test_liveness_and_readiness(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}

def test_readiness_reports_database_unavailable(client, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from app.db import get_db
    from app.main import app

    class UnavailableSession:
        def execute(self, *_args, **_kwargs):
            raise SQLAlchemyError("database unavailable")

    def unavailable_db():
        yield UnavailableSession()

    monkeypatch.setitem(app.dependency_overrides, get_db, unavailable_db)
    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["detail"] == "Database is unavailable"

def test_readiness_reports_search_queue_unavailable(client, monkeypatch):
    import redis

    monkeypatch.setattr(settings, "async_search_enabled", True)

    def unavailable_redis(*_args, **_kwargs):
        raise redis.exceptions.RedisError("search queue unavailable")

    monkeypatch.setattr(redis.Redis, "from_url", unavailable_redis)
    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["detail"] == "Search queue is unavailable"


def test_auth_and_protected_route(client, account):
    assert account["user"]["id"]
    assert client.get("/api/v1/auth/me").status_code == 401
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["email"] == "person@example.com"
    assert client.post("/api/v1/auth/logout").json()["status"] == "logged_out"


def test_upload_validation_forensics_and_delete(client, account):
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    denied = client.post("/api/v1/images/upload", headers=headers, files={"file": ("x.svg", b"<svg/>", "image/svg+xml")}, data={"consent": "true"})
    assert denied.status_code == 415
    uploaded = client.post("/api/v1/images/upload", headers=headers,
                           files={"file": ("sample.jpg", _jpeg(), "image/jpeg")}, data={"consent": "true"})
    assert uploaded.status_code == 201, uploaded.text
    data = uploaded.json()
    assert data["result"]["dimensions"] == {"width": 64, "height": 48}
    assert data["result"]["sha256"]
    duplicate = client.post("/api/v1/images/upload", headers=headers,
        files={"file": ("sample-again.jpg", _jpeg(), "image/jpeg")}, data={"consent": "true"})
    assert duplicate.status_code == 201, duplicate.text
    assert duplicate.json()["result"]["duplicate"]["exact"] is True
    forensic = client.post("/api/v1/forensics/analyze", headers=headers, json={"uploaded_image_id": data["id"]})
    assert forensic.status_code == 201
    assert forensic.json()["findings"]["phash"]
    assert client.delete(f"/api/v1/images/{data['id']}", headers=headers).json()["status"] == "deleted"
    assert client.get(f"/api/v1/images/{data['id']}", headers=headers).status_code == 404


def test_upload_duplicate_detection_uses_near_match_without_loading_full_records(client, account):
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    original = client.post(
        "/api/v1/images/upload", headers=headers,
        files={"file": ("sample.jpg", _jpeg(), "image/jpeg")}, data={"consent": "true"},
    ).json()
    changed = BytesIO()
    Image.new("RGB", (64, 48), (41, 101, 161)).save(changed, format="JPEG")

    similar = client.post(
        "/api/v1/images/upload", headers=headers,
        files={"file": ("similar.jpg", changed.getvalue(), "image/jpeg")}, data={"consent": "true"},
    )

    assert similar.status_code == 201, similar.text
    assert similar.json()["result"]["duplicate"] == {
        "exact": False,
        "similar_existing_analysis_id": original["id"],
    }


def test_upload_rejects_mismatched_and_oversized_files(client, account):
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    mismatch = client.post("/api/v1/images/upload", headers=headers,
        files={"file": ("fake.jpg", b"not a JPEG", "image/jpeg")}, data={"consent": "true"})
    assert mismatch.status_code == 400
    oversized = b"x" * (12 * 1024 * 1024 + 1)
    response = client.post("/api/v1/images/upload", headers=headers,
        files={"file": ("large.jpg", oversized, "image/jpeg")}, data={"consent": "true"})
    assert response.status_code == 413


def test_account_isolation_and_admin_denial(client, account):
    upload_headers = {"Authorization": f"Bearer {account['access_token']}"}
    second = client.post("/api/v1/auth/register", json={"email": "other@example.com", "password": "another-long-password"}).json()
    own = client.post("/api/v1/images/upload", headers=upload_headers,
                      files={"file": ("sample.jpg", _jpeg(), "image/jpeg")}, data={"consent": "true"}).json()
    other_headers = {"Authorization": f"Bearer {second['access_token']}"}
    assert client.get(f"/api/v1/images/{own['id']}", headers=other_headers).status_code == 404
    assert client.get("/api/v1/admin/users", headers=other_headers).status_code == 403


def test_admin_role_requires_operator_provisioning(client):
    response = client.post("/api/v1/auth/register", json={"email": "admin@example.com", "password": "another-long-password"})
    assert response.status_code == 201
    assert response.json()["user"]["role"] == "user"
    from app.manage import promote_admin
    assert promote_admin("admin@example.com") == 0
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.get("/api/v1/admin/users", headers=headers).status_code == 200


def test_retention_deletes_image_after_selected_window(client, account):
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    response = client.post("/api/v1/images/upload", headers=headers,
                           files={"file": ("sample.jpg", _jpeg(), "image/jpeg")}, data={"consent": "true"})
    assert response.status_code == 201, response.text
    image_id = response.json()["id"]
    assert client.patch("/api/v1/privacy/settings", headers=headers, json={"retention_days": 7}).status_code == 200
    with SessionLocal() as db:
        row = db.get(Analysis, UUID(image_id))
        row.created_at = datetime.now(timezone.utc) - timedelta(days=8)
        db.commit()
    assert cleanup_expired() == 1
    assert client.get(f"/api/v1/images/{image_id}", headers=headers).status_code == 404


def test_privacy_export_and_retention(client, account):
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    update = client.patch("/api/v1/privacy/settings", headers=headers, json={"retention_days": 60})
    assert update.status_code == 200 and update.json()["retention_days"] == 60
    exported = client.get("/api/v1/privacy/export", headers=headers)
    assert exported.status_code == 200
    assert exported.json()["account"]["email"] == "person@example.com"
    assert "password_hash" not in exported.text


def test_no_authorized_index_means_no_fabricated_matches_and_pdf_download(client, account):
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    upload = client.post("/api/v1/images/upload", headers=headers,
                         files={"file": ("sample.jpg", _jpeg(), "image/jpeg")}, data={"consent": "true"}).json()
    searched = client.post("/api/v1/search", headers=headers, json={"uploaded_image_id": upload["id"]})
    assert searched.status_code == 201
    assert searched.json()["status"] == "not_configured"
    assert searched.json()["similarity"]["matches"] == []
    forensic = client.post("/api/v1/forensics/analyze", headers=headers, json={"uploaded_image_id": upload["id"]}).json()
    report = client.post("/api/v1/reports/generate", headers=headers, json={"forensic_analysis_id": forensic["id"]})
    assert report.status_code == 201, report.text
    downloaded = client.get(f"/api/v1/reports/{report.json()['id']}/download", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"] == "application/pdf"
    assert downloaded.content.startswith(b"%PDF")
    empty_csv = client.get(
        f"/api/v1/search/{searched.json()['id']}/results.csv",
        headers=headers,
    )
    assert empty_csv.status_code == 200
    assert "No results were returned; no sources were successfully searched." in empty_csv.text


def test_authorized_search_results_persist_combined_score_and_method(client, account, monkeypatch):
    from app.models import ImageCollection, ImageEmbedding

    with SessionLocal() as db:
        collection = ImageCollection(
            slug="approved-fixture",
            title="Approved fixture",
            authorization_status="authorized",
            is_searchable=True,
        )
        db.add(collection)
        db.flush()
        db.add(ImageEmbedding(
            collection_id=collection.id,
            source_reference="https://collection.example/photo",
            authorization_reference="license-reference",
            vector=[0.1],
            model_name="test-model",
            vector_index=0,
        ))
        db.commit()
    monkeypatch.setattr("app.vector_search.search", lambda *_args, **_kwargs: {
        "status": "complete",
        "model": "test-model",
        "metric": "cosine_similarity",
        "query_embedding": [0.1],
        "matches": [{
            "score": 0.9,
            "score_percent": 95.0,
            "combined_score": 91.2,
            "match_category": "high_visual_similarity",
            "score_method": "Heuristic visual review score; not a probability.",
            "evidence": {
                "openclip_cosine": 0.9,
                "perceptual_hash_hamming_distance": 8,
                "aspect_ratio_similarity": 0.99,
                "ocr_overlap": {"status": "not_computed"},
            },
            "collection_id": "approved-fixture",
            "source_reference": "https://collection.example/photo",
            "index_position": 0,
            "image_type": "photo",
            "uploaded_at": None,
            "thumbnail": None,
            "explanation": "Measured visual signals only.",
        }],
    })
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    upload = client.post(
        "/api/v1/images/upload",
        headers=headers,
        files={"file": ("sample.jpg", _jpeg(), "image/jpeg")},
        data={"consent": "true", "collection": "approved-fixture"},
    )
    assert upload.status_code == 201, upload.text
    search_id = upload.json()["result"]["similarity"]["search_id"]

    results = client.get(f"/api/v1/search/{search_id}/results", headers=headers)
    assert results.status_code == 200
    item = results.json()["items"][0]
    assert item["similarity_score"] == 91.2
    assert item["match_category"] == "high_visual_similarity"
    assert item["evidence"]["openclip_cosine"] == 0.9
    assert item["source_url"] == "https://collection.example/photo"


def test_public_web_search_requires_consent_and_persists_owner_scoped_results(client, account, monkeypatch):
    monkeypatch.setattr(settings, "public_image_search_enabled", True)
    monkeypatch.setattr(settings, "google_cloud_project", "test-project")
    sent_images = []
    provider_result = {
        "status": "complete",
        "provider": "google_cloud_vision_web_detection",
        "items": [{
            "id": "test-page",
            "source_url": "https://publisher.example/photo",
            "page_title": '=HYPERLINK("https://evil.example","open")',
            "match_type": "full",
            "matching_image_urls": ["https://cdn.example/photo.jpg"],
            "provider": "google_cloud_vision_web_detection",
        }],
    }

    def fake_search(image_bytes):
        sent_images.append(image_bytes)
        return provider_result

    monkeypatch.setattr("app.main.search_public_web", fake_search)
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    upload = client.post(
        "/api/v1/images/upload",
        headers=headers,
        files={"file": ("sample.jpg", _jpeg(), "image/jpeg")},
        data={"consent": "true"},
    ).json()
    search_id = upload["result"]["similarity"]["search_id"]

    before_public_search = client.get(
        f"/api/v1/search/{search_id}/coverage",
        headers=headers,
    ).json()
    assert before_public_search["providers"][0]["status"] == "consent_required"
    assert before_public_search["providers"][0]["searched"] is False
    assert all(not provider["searched"] for provider in before_public_search["providers"][1:])

    rejected = client.post(
        f"/api/v1/search/{search_id}/public-web",
        headers=headers,
        json={"consent": False},
    )
    assert rejected.status_code == 400
    assert sent_images == []

    response = client.post(
        f"/api/v1/search/{search_id}/public-web",
        headers=headers,
        json={"consent": True},
    )
    assert response.status_code == 200
    assert response.json() == provider_result
    assert sent_images == [_jpeg()]

    results = client.get(f"/api/v1/search/{search_id}/results", headers=headers)
    assert results.status_code == 200
    assert results.json()["providers"] == provider_result
    assert len(results.json()["items"]) == 1
    assert results.json()["items"][0]["similarity_score"] is None
    assert results.json()["items"][0]["match_category"] == "exact_or_near_exact"
    assert results.json()["items"][0]["verification_status"] == "provider_reported_not_independently_verified"
    search_report = client.get(f"/api/v1/search/{search_id}/report", headers=headers)
    assert search_report.status_code == 200
    assert search_report.json()["results"][0]["source_url"] == "https://publisher.example/photo"
    csv_report = client.get(f"/api/v1/search/{search_id}/results.csv", headers=headers)
    assert csv_report.status_code == 200
    csv_rows = list(csv.DictReader(StringIO(csv_report.text)))
    assert csv_rows[0]["title"].startswith("'=HYPERLINK(")
    assert csv_rows[0]["providers_searched"] == "google_cloud_vision_web_detection"
    assert csv_rows[0]["original_source_url"] == "https://cdn.example/photo.jpg"
    pdf_report = client.get(f"/api/v1/search/{search_id}/report.pdf", headers=headers)
    assert pdf_report.status_code == 200
    assert pdf_report.headers["content-type"] == "application/pdf"
    assert pdf_report.content.startswith(b"%PDF")
    assert b"Search coverage" in pdf_report.content
    assert b"publisher.example/photo" in pdf_report.content
    assert b"not independently verified" in pdf_report.content

    coverage = client.get(f"/api/v1/search/{search_id}/coverage", headers=headers)
    assert coverage.status_code == 200
    assert coverage.json()["completion_status"] == "completed"
    assert coverage.json()["providers_searched"] == ["google_cloud_vision_web_detection"]
    web_coverage = coverage.json()["providers"][0]
    assert web_coverage["status"] == "complete"
    assert web_coverage["searched"] is True
    assert all(not provider["searched"] for provider in coverage.json()["providers"][1:])

    filtered = client.get(
        f"/api/v1/search/{search_id}/results?source=public_web&match_category=exact_or_near_exact&sort=newest",
        headers=headers,
    )
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) == 1
    assert client.get(
        f"/api/v1/search/{search_id}/results?source=public_web&score_min=1",
        headers=headers,
    ).json()["items"] == []

    saved = client.post(
        "/api/v1/results/test-page/save",
        headers=headers,
        json={"search_id": search_id},
    )
    assert saved.status_code == 201
    assert saved.json()["status"] == "saved"
    assert client.post(
        "/api/v1/results/test-page/save",
        headers=headers,
        json={"search_id": search_id},
    ).status_code == 200
    assert client.get("/api/v1/results/saved", headers=headers).json()["pagination"]["total"] == 1
    history = client.get("/api/v1/history", headers=headers)
    assert history.status_code == 200
    assert history.json()["items"][0]["id"] == str(search_id)

    second = client.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "password": "another-long-password"},
    ).json()
    other_headers = {"Authorization": f"Bearer {second['access_token']}"}
    assert client.get(f"/api/v1/search/{search_id}", headers=other_headers).status_code == 404
    assert client.get(f"/api/v1/search/{search_id}/coverage", headers=other_headers).status_code == 404
    assert client.get(f"/api/v1/search/{search_id}/results.csv", headers=other_headers).status_code == 404
    assert client.get(f"/api/v1/search/{search_id}/report.pdf", headers=other_headers).status_code == 404
    assert client.get("/api/v1/history", headers=other_headers).json()["items"] == []
    assert client.post(
        "/api/v1/results/test-page/save",
        headers=other_headers,
        json={"search_id": search_id},
    ).status_code == 404
    assert client.delete(
        f"/api/v1/results/saved/{saved.json()['id']}",
        headers=other_headers,
    ).status_code == 404
    assert client.delete(
        f"/api/v1/results/saved/{saved.json()['id']}",
        headers=headers,
    ).json()["status"] == "deleted"
    assert client.get("/api/v1/results/saved", headers=headers).json()["pagination"]["total"] == 0
    client.post(
        "/api/v1/results/test-page/save",
        headers=headers,
        json={"search_id": search_id},
    )

    exported = client.get("/api/v1/privacy/export", headers=headers).json()
    assert exported["searches"][0]["provider_results"] == provider_result
    assert exported["saved_search_results"][0]["result_data"]["id"] == "test-page"

    generated = client.post(
        "/api/v1/reports/generate",
        headers=headers,
        json={"search_id": search_id},
    )
    assert generated.status_code == 201
    with SessionLocal() as db:
        from app.models import GeneratedReport
        report = db.query(GeneratedReport).filter_by(id=UUID(generated.json()["id"])).one()
        assert report.report_data["search"]["public_results"] == provider_result

    assert client.delete(f"/api/v1/search/{search_id}", headers=headers).json()["status"] == "deleted"
    assert client.get("/api/v1/results/saved", headers=headers).json()["pagination"]["total"] == 0
    with SessionLocal() as db:
        from app.models import VisualSearch
        record = db.query(VisualSearch).filter_by(id=UUID(search_id)).first()
        assert record.provider_results == {}
        assert record.filters == {}


def test_async_search_worker_completes_without_external_index(client, account, monkeypatch):
    monkeypatch.setattr(settings, "async_search_enabled", True)
    from app.worker import process_visual_search
    monkeypatch.setattr(process_visual_search, "delay", lambda search_id: None)
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    upload = client.post("/api/v1/images/upload", headers=headers,
                         files={"file": ("sample.jpg", _jpeg(), "image/jpeg")}, data={"consent": "true"})
    assert upload.status_code == 201, upload.text
    result = upload.json()["result"]["similarity"]
    assert result["status"] == "queued"
    processed = process_visual_search.run(result["search_id"])
    assert processed["status"] == "not_configured"
    poll = client.get(f"/api/v1/search/{result['search_id']}", headers=headers)
    assert poll.status_code == 200
    assert poll.json()["status"] == "not_configured"
    detail = client.get(f"/api/v1/images/{upload.json()['id']}", headers=headers)
    assert detail.json()["result"]["similarity"]["status"] == "not_configured"


def test_password_confirmation_is_required_for_account_deletion(client, account):
    headers = {"Authorization": f"Bearer {account['access_token']}"}
    rejected = client.request("DELETE", "/api/v1/privacy/account", headers=headers, json={"password": "wrong-password-long"})
    assert rejected.status_code == 403
    deleted = client.request("DELETE", "/api/v1/privacy/account", headers=headers, json={"password": "a-long-test-password"})
    assert deleted.status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
