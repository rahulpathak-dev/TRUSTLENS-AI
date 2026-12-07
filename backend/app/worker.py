"""Optional Celery worker for model-backed visual searches."""
from celery import Celery

from .config import settings

celery_app = Celery("trustlens", broker=settings.celery_broker_url, backend=settings.celery_broker_url)
celery_app.conf.update(task_track_started=True, task_acks_late=True, worker_prefetch_multiplier=1)


@celery_app.task(name="trustlens.process_visual_search", autoretry_for=(OSError,), retry_backoff=True, max_retries=3)
def process_visual_search(search_id: str) -> dict:
    from pathlib import Path
    import uuid
    from PIL import Image
    from .db import SessionLocal
    from .models import ImageCollection, ImageEmbedding, ImageMatch, Notification, UploadedImage, VisualSearch
    from .vector_search import search as vector_search

    with SessionLocal() as db:
        record = db.get(VisualSearch, uuid.UUID(search_id))
        if record is None or record.deleted_at is not None:
            return {"status": "deleted"}
        uploaded = db.get(UploadedImage, record.uploaded_image_id)
        if uploaded is None or not Path(uploaded.image_path).is_file():
            record.status = "failed"; record.error_code = "source_image_missing"; db.commit()
            return {"status": record.status}
        record.status = "processing"; db.commit()
        db.query(ImageMatch).filter_by(search_id=record.id).delete(synchronize_session=False)
        filters = record.filters or {}
        try:
            with Image.open(uploaded.image_path) as image:
                result = vector_search(image, collection=filters.get("collection"), image_type=filters.get("image_type"),
                    date_from=filters.get("date_from"), date_to=filters.get("date_to"),
                    threshold=float(filters.get("threshold", 0.2)), limit=int(filters.get("limit", 12)),
                    query_sha256=uploaded.sha256)
        except Exception:
            record.status = "failed"; record.error_code = "visual_search_unavailable"; db.commit()
            uploaded.result = {**uploaded.result, "similarity": {"status": "unavailable", "matches": [], "search_id": str(record.id), "message": "Authorized collection search could not be completed. Check worker and model availability."}}
            db.commit()
            return {"status": record.status}
        vector = result.pop("query_embedding", None)
        record.status = result.get("status", "unavailable")
        record.query_embedding = vector
        record.result_count = len(result.get("matches", []))
        collection = db.query(ImageCollection).filter_by(slug=filters.get("collection"), is_searchable=True).first() if filters.get("collection") else None
        record.collection_id = collection.id if collection else None
        for match in result.get("matches", []):
            asset = db.query(ImageEmbedding).join(ImageCollection).filter(
                ImageCollection.slug == match.get("collection_id"), ImageEmbedding.vector_index == match.get("index_position")
            ).first()
            if asset:
                db.add(ImageMatch(search_id=record.id, embedding_id=asset.id, cosine_score=match["score"],
                                  normalized_score=match["score_percent"], combined_score=match.get("combined_score"),
                                  match_category=match.get("match_category", "possible_related_image"),
                                  evidence=match.get("evidence", {}), explanation=match["explanation"]))
            match.pop("index_position", None)
        result["search_id"] = str(record.id)
        uploaded.result = {**uploaded.result, "similarity": result}
        db.add(Notification(user_id=record.user_id, kind="search_completed", title="Visual search complete",
                            message="Your authorized collection search has finished.", reference_id=record.id))
        db.commit()
        return {"status": record.status, "result_count": record.result_count}
