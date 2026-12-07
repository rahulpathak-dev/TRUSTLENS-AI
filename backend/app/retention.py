import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .config import settings
from .db import SessionLocal
from .models import Analysis, VerificationRequest, UserProfile, VisualSearch, ForensicAnalysis, GeneratedReport
from sqlalchemy import or_

def cleanup_expired() -> int:
    now = datetime.now(timezone.utc)
    with SessionLocal() as profile_db:
        profiles = {p.user_id: p.retention_days for p in profile_db.query(UserProfile).all() if p.retention_days is not None}
    # Query from the shortest configured lifetime so records can expire before
    # the 365-day maximum; each candidate is then checked against its owner’s
    # own retention setting below.
    minimum_retention = min([settings.upload_retention_days, *profiles.values()])
    deleted = 0
    with SessionLocal() as db:
        cutoff = now - timedelta(days=minimum_retention)
        analyses = db.query(Analysis).filter(Analysis.created_at < cutoff).all()
        requests = db.query(VerificationRequest).filter(VerificationRequest.created_at < cutoff).all()
        root = Path(settings.upload_dir).resolve()
        for row in [*analyses, *requests]:
            retention_days = profiles.get(row.user_id) or settings.upload_retention_days
            created_at = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
            if retention_days <= 0 or created_at > now - timedelta(days=retention_days):
                continue
            path_value = row.image_path if isinstance(row, Analysis) else row.verification_image_path
            if path_value:
                path = Path(path_value).resolve()
                if path.is_relative_to(root) and path.is_file():
                    path.unlink()
            if isinstance(row, Analysis):
                search_ids = [value[0] for value in db.query(VisualSearch.id).filter_by(uploaded_image_id=row.id).all()]
                forensic_ids = [value[0] for value in db.query(ForensicAnalysis.id).filter_by(uploaded_image_id=row.id).all()]
                db.query(GeneratedReport).filter(or_(GeneratedReport.search_id.in_(search_ids) if search_ids else False,
                                                      GeneratedReport.forensic_analysis_id.in_(forensic_ids) if forensic_ids else False)).delete(synchronize_session=False)
            db.delete(row)
            deleted += 1
        db.commit()
    return deleted

async def retention_worker():
    while True:
        await asyncio.to_thread(cleanup_expired)
        await asyncio.sleep(24 * 60 * 60)
