"""OpenCLIP image embeddings and FAISS retrieval for an explicitly authorized manifest."""
import json
import hashlib
import math
import os
import threading
from datetime import datetime
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps
Image.MAX_IMAGE_PIXELS = 25_000_000

MODEL = os.getenv("OPENCLIP_MODEL", "ViT-B-32")
PRETRAINED = os.getenv("OPENCLIP_PRETRAINED", "laion2b_s34b_b79k")
INDEX_DIR = Path(os.getenv("AUTHORIZED_INDEX_DIR", "/data/index"))
MANIFEST_PATH = INDEX_DIR / "assets.json"
FAISS_PATH = INDEX_DIR / "assets.faiss"
_model = None
_preprocess = None
_device = None
_index_lock = threading.RLock()
_index_signature = None
_index = None
_assets = None


def configured() -> bool:
    return FAISS_PATH.is_file() and MANIFEST_PATH.is_file()


def _load_model():
    global _model, _preprocess, _device
    if _model is None:
        import open_clip
        import torch
        _device = "cuda" if torch.cuda.is_available() else "cpu"
        _model, _, _preprocess = open_clip.create_model_and_transforms(MODEL, pretrained=PRETRAINED, device=_device)
        _model.eval()
    return _model, _preprocess, _device


def image_embedding(image: Image.Image) -> np.ndarray:
    import torch
    model, preprocess, device = _load_model()
    tensor = preprocess(ImageOps.exif_transpose(image).convert("RGB")).unsqueeze(0).to(device)
    with torch.inference_mode():
        vector = model.encode_image(tensor).float()
        vector /= vector.norm(dim=-1, keepdim=True).clamp(min=1e-12)
    return vector.cpu().numpy().astype("float32")


def _perceptual_hash(image: Image.Image) -> str:
    import imagehash
    normalized = ImageOps.exif_transpose(image).convert("RGB")
    normalized.thumbnail((1024, 1024))
    return str(imagehash.phash(normalized))


def _center_crop_variants(image: Image.Image) -> list[Image.Image]:
    oriented = ImageOps.exif_transpose(image).convert("RGB")
    oriented.thumbnail((1024, 1024))
    variants = [oriented]
    width, height = oriented.size
    for retained_fraction in (0.9, 0.75):
        crop_width = max(1, int(width * retained_fraction))
        crop_height = max(1, int(height * retained_fraction))
        left = (width - crop_width) // 2
        top = (height - crop_height) // 2
        variants.append(oriented.crop((left, top, left + crop_width, top + crop_height)))
    return variants


def score_match_evidence(
    query: Image.Image,
    candidate: Image.Image,
    cosine_score: float,
    *,
    query_sha256: str | None = None,
    candidate_sha256: str | None = None,
    candidate_phash: str | None = None,
) -> dict[str, Any]:
    """Combine visual evidence into a review score, never an identity probability."""
    query_oriented = ImageOps.exif_transpose(query)
    candidate_oriented = ImageOps.exif_transpose(candidate)
    query_dimensions = {"width": query_oriented.width, "height": query_oriented.height}
    candidate_dimensions = {"width": candidate_oriented.width, "height": candidate_oriented.height}
    query_image = query_oriented.convert("RGB")
    candidate_image = candidate_oriented.convert("RGB")
    query_image.thumbnail((1024, 1024))
    candidate_image.thumbnail((1024, 1024))
    query_hash = _perceptual_hash(query_image)
    candidate_hash = candidate_phash or _perceptual_hash(candidate_image)
    direct_hash_distance = (int(query_hash, 16) ^ int(candidate_hash, 16)).bit_count()
    query_variants = [_perceptual_hash(image) for image in _center_crop_variants(query_image)]
    candidate_variants = [_perceptual_hash(image) for image in _center_crop_variants(candidate_image)]
    crop_hash_distance = min(
        (int(query_hash, 16) ^ int(candidate_hash, 16)).bit_count()
        for query_hash in query_variants
        for candidate_hash in candidate_variants
    )
    query_ratio = query_image.width / max(query_image.height, 1)
    candidate_ratio = candidate_image.width / max(candidate_image.height, 1)
    aspect_ratio_delta = abs(math.log(query_ratio / candidate_ratio))
    aspect_similarity = math.exp(-aspect_ratio_delta)
    perceptual_similarity = 1 - crop_hash_distance / 64
    embedding_similarity = (max(-1.0, min(1.0, cosine_score)) + 1) / 2
    combined_score = round(
        100 * (
            0.6 * embedding_similarity
            + 0.3 * perceptual_similarity
            + 0.1 * aspect_similarity
        ),
        1,
    )
    exact_file = bool(query_sha256 and candidate_sha256 and query_sha256 == candidate_sha256)
    if exact_file or direct_hash_distance <= 4:
        category = "exact_or_near_exact"
    elif crop_hash_distance <= 4 and direct_hash_distance > 4:
        category = "partial_or_cropped_match"
    elif combined_score >= 85:
        category = "high_visual_similarity"
    else:
        category = "possible_related_image"
    return {
        "combined_score": combined_score,
        "match_category": category,
        "score_method": (
            "Heuristic weighted review score: 60% normalized OpenCLIP cosine, "
            "30% crop-tolerant perceptual hash, and 10% aspect-ratio similarity. "
            "It is not a probability."
        ),
        "evidence": {
            "openclip_cosine": round(cosine_score, 4),
            "perceptual_hash_hamming_distance": direct_hash_distance,
            "crop_tolerant_hash_hamming_distance": crop_hash_distance,
            "aspect_ratio_similarity": round(aspect_similarity, 4),
            "query_dimensions": query_dimensions,
            "candidate_dimensions": candidate_dimensions,
            "exact_file_bytes": exact_file,
            "ocr_overlap": {"status": "not_computed", "reason": "OCR matching is not configured."},
        },
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_index():
    global _index_signature, _index, _assets
    with _index_lock:
        signature = (
            FAISS_PATH.stat().st_mtime_ns,
            FAISS_PATH.stat().st_size,
            MANIFEST_PATH.stat().st_mtime_ns,
            MANIFEST_PATH.stat().st_size,
        )
        if signature != _index_signature:
            import faiss
            _index = faiss.read_index(str(FAISS_PATH))
            _assets = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            _index_signature = signature
        return _index, _assets


def _clear_index_cache() -> None:
    global _index_signature, _index, _assets
    with _index_lock:
        _index_signature = None
        _index = None
        _assets = None


def search(image: Image.Image, *, collection: str | None = None, image_type: str | None = None,
           date_from: str | None = None, date_to: str | None = None,
           threshold: float = 0.2, limit: int = 12,
           query_sha256: str | None = None) -> dict[str, Any]:
    if not configured():
        return {"status": "not_configured", "matches": [], "message": "No authorized image collection is indexed. Search is unavailable until a permitted collection is configured."}
    index, manifest = _load_index()
    if manifest.get("model") != MODEL or manifest.get("pretrained") != PRETRAINED:
        return {"status": "unavailable", "matches": [], "message": "The collection index was built with a different model configuration. Rebuild it before searching."}
    assets = manifest["assets"]
    if index.ntotal != len(assets):
        return {"status": "unavailable", "matches": [], "message": "The collection index is inconsistent. Rebuild it before searching."}
    start = date.fromisoformat(date_from) if date_from else None
    end = date.fromisoformat(date_to) if date_to else None
    vector = image_embedding(image)
    ranked: list[tuple[int, float]] = []
    candidate_limit = min(200, limit * 4)
    searched = 0
    while searched < index.ntotal and len(ranked) < candidate_limit:
        candidate_count = min(index.ntotal, max(searched * 2, limit * 4, 32))
        scores, ids = index.search(vector, candidate_count)
        for score, position in zip(scores[0][searched:candidate_count], ids[0][searched:candidate_count]):
            if position < 0:
                continue
            asset = assets[int(position)]
            if collection and asset["collection_id"] != collection:
                continue
            if image_type and asset.get("image_type") != image_type:
                continue
            uploaded = asset.get("uploaded_at")
            asset_date = date.fromisoformat(uploaded[:10]) if uploaded else None
            if start and (asset_date is None or asset_date < start):
                continue
            if end and (asset_date is None or asset_date > end):
                continue
            cosine = float(score)
            if cosine >= threshold:
                ranked.append((int(position), cosine))
                if len(ranked) >= limit:
                    break
        searched = candidate_count

    matches = []
    for position, cosine in ranked:
        asset = assets[position]
        uploaded = asset.get("uploaded_at")
        thumb = _thumbnail(asset["image_path"])
        try:
            with Image.open(asset["image_path"]) as candidate_image:
                evidence = score_match_evidence(
                    image,
                    candidate_image,
                    cosine,
                    query_sha256=query_sha256,
                    candidate_sha256=asset.get("sha256") or _sha256_file(Path(asset["image_path"])),
                    candidate_phash=asset.get("phash"),
                )
        except (OSError, KeyError):
            normalized_cosine = (max(-1.0, min(1.0, cosine)) + 1) / 2
            evidence = {
                "combined_score": round(normalized_cosine * 100, 1),
                "match_category": "possible_related_image",
                "score_method": "Normalized OpenCLIP cosine only; candidate fingerprint evidence is unavailable.",
                "evidence": {
                    "openclip_cosine": round(cosine, 4),
                    "perceptual_hash_hamming_distance": None,
                    "crop_tolerant_hash_hamming_distance": None,
                    "aspect_ratio_similarity": None,
                    "ocr_overlap": {"status": "not_computed", "reason": "OCR matching is not configured."},
                },
            }
        matches.append({"score": round(max(-1.0, min(1.0, cosine)), 4),
                        "score_percent": round((max(-1.0, min(1.0, cosine)) + 1) * 50, 1),
                        **evidence,
                        "collection_id": asset["collection_id"], "source_reference": asset["source_reference"],
                        "index_position": position,
                        "image_type": asset.get("image_type"), "uploaded_at": uploaded,
                        "thumbnail": thumb,
                        "explanation": evidence["score_method"] + " Visual similarity does not establish shared identity, ownership, or provenance."})
        if len(matches) >= limit:
            break
    matches.sort(key=lambda match: match["combined_score"], reverse=True)
    matches = matches[:limit]
    return {"status": "complete", "model": f"{MODEL}/{PRETRAINED}", "metric": "cosine_similarity",
            "threshold": threshold, "query_embedding": vector[0].tolist(), "matches": matches,
            "message": "No collection entries met the selected similarity threshold." if not matches else None}


def _thumbnail(image_path: str) -> str | None:
    import base64
    from io import BytesIO
    path = Path(image_path)
    try:
        with Image.open(path) as image:
            image.thumbnail((240, 240))
            buffer = BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=68, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception:
        return None


def build_index(manifest_path: Path, destination: Path) -> int:
    """Build an IndexFlatIP over only explicitly authorized, locally stored assets."""
    import faiss
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("Manifest must be a non-empty JSON list")
    root = manifest_path.resolve().parent
    vectors, accepted = [], []
    for entry in entries:
        required = ("collection_id", "image_path", "source_reference", "authorization_status", "consent_reference")
        if any(not entry.get(key) for key in required) or entry["authorization_status"] != "authorized":
            raise ValueError("Every indexed item needs collection, source, authorization_status=authorized, and consent_reference")
        source = Path(entry["image_path"])
        source = source.resolve() if source.is_absolute() else (root / source).resolve()
        if not source.is_relative_to(root) or not source.is_file():
            raise ValueError(f"Manifest image must be a readable file under the manifest folder: {entry['image_path']}")
        with Image.open(source) as image:
            image.verify()
        with Image.open(source) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 25_000_000:
                raise ValueError(f"Unsupported image type or dimensions in collection: {entry['image_path']}")
            vectors.append(image_embedding(image))
            phash = _perceptual_hash(image)
        uploaded_at = str(entry.get("uploaded_at") or "")
        if uploaded_at:
            date.fromisoformat(uploaded_at[:10])
        accepted.append({"collection_id": str(entry["collection_id"]), "image_path": str(source),
                         "source_reference": str(entry["source_reference"]), "image_type": str(entry.get("image_type") or "image"),
                         "uploaded_at": uploaded_at, "authorization_status": "authorized",
                         "consent_reference": str(entry["consent_reference"]), "index_position": len(accepted),
                         "sha256": _sha256_file(source), "phash": phash})
    matrix = np.concatenate(vectors, axis=0).astype("float32")
    index = faiss.IndexFlatIP(matrix.shape[1])
    index.add(matrix)
    destination.mkdir(parents=True, exist_ok=True)
    temp_faiss = destination / "assets.faiss.tmp"
    temp_json = destination / "assets.json.tmp"
    faiss.write_index(index, str(temp_faiss))
    temp_json.write_text(json.dumps({"model": MODEL, "pretrained": PRETRAINED, "assets": accepted}, ensure_ascii=False), encoding="utf-8")
    temp_faiss.replace(destination / "assets.faiss")
    temp_json.replace(destination / "assets.json")
    _clear_index_cache()
    _sync_database(accepted, vectors)
    return len(accepted)


def _sync_database(assets: list[dict], vectors: list[np.ndarray]) -> None:
    from .db import SessionLocal
    from .models import ImageCollection, ImageEmbedding, ImageMatch
    from sqlalchemy import delete
    grouped: dict[str, list[tuple[dict, list[float]]]] = {}
    for asset, vector in zip(assets, vectors):
        grouped.setdefault(asset["collection_id"], []).append((asset, vector[0].tolist()))
    with SessionLocal() as db:
        for collection in db.query(ImageCollection).all():
            collection.is_searchable = False
        for slug, records in grouped.items():
            collection = db.query(ImageCollection).filter_by(slug=slug).first()
            if collection is None:
                collection = ImageCollection(slug=slug, title=slug, authorization_status="authorized", is_searchable=True)
                db.add(collection); db.flush()
            else:
                collection.authorization_status = "authorized"; collection.is_searchable = True
            current = {row.source_reference: row for row in db.query(ImageEmbedding).filter_by(collection_id=collection.id).all()}
            retained = set()
            for asset, vector in records:
                uploaded = asset.get("uploaded_at")
                source_uploaded_at = datetime.fromisoformat(uploaded.replace("Z", "+00:00")) if uploaded else None
                row = current.get(asset["source_reference"])
                if row is None:
                    row = ImageEmbedding(collection_id=collection.id, source_reference=asset["source_reference"])
                    db.add(row)
                row.authorization_reference = asset["consent_reference"]
                row.image_path = asset["image_path"]
                row.image_type = asset["image_type"]
                row.source_uploaded_at = source_uploaded_at
                row.vector = vector
                row.model_name = f"{MODEL}/{PRETRAINED}"
                row.vector_index = asset["index_position"]
                retained.add(asset["source_reference"])
            for source_reference, stale in current.items():
                if source_reference not in retained:
                    db.execute(delete(ImageMatch).where(ImageMatch.embedding_id == stale.id))
                    db.delete(stale)
            collection.is_searchable = True
        for collection in db.query(ImageCollection).filter_by(is_searchable=False).all():
            stale_rows = db.query(ImageEmbedding).filter_by(collection_id=collection.id).all()
            for stale in stale_rows:
                db.execute(delete(ImageMatch).where(ImageMatch.embedding_id == stale.id))
                db.delete(stale)
        db.commit()
