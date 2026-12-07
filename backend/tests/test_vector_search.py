import json
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image

from app import vector_search


class FakeIndex:
    ntotal = 100

    def __init__(self):
        self.sizes = []
        self.scores = np.linspace(1.0, 0.01, self.ntotal, dtype="float32")

    def search(self, _query, count):
        self.sizes.append(count)
        positions = np.arange(count, dtype="int64")
        return self.scores[:count][None, :], positions[None, :]


def _assets():
    return [
        {
            "collection_id": "authorized",
            "image_type": "target" if position == 90 else "other",
            "uploaded_at": "2026-12-01T00:00:00Z",
            "source_reference": f"synthetic://asset/{position}",
            "image_path": f"asset-{position}.png",
        }
        for position in range(100)
    ]


def test_search_caches_index_and_expands_candidates_for_filters(tmp_path, monkeypatch):
    assets = _assets()
    index = FakeIndex()
    manifest_path = tmp_path / "assets.json"
    faiss_path = tmp_path / "assets.faiss"
    manifest_path.write_text(json.dumps({
        "model": vector_search.MODEL,
        "pretrained": vector_search.PRETRAINED,
        "assets": assets,
    }), encoding="utf-8")
    faiss_path.write_bytes(b"fake index")
    reads = []
    monkeypatch.setitem(sys.modules, "faiss", SimpleNamespace(
        read_index=lambda _path: reads.append(_path) or index
    ))
    monkeypatch.setattr(vector_search, "FAISS_PATH", faiss_path)
    monkeypatch.setattr(vector_search, "MANIFEST_PATH", manifest_path)
    monkeypatch.setattr(vector_search, "image_embedding", lambda _image: np.array([[1.0]], dtype="float32"))
    monkeypatch.setattr(vector_search, "_thumbnail", lambda _path: None)
    monkeypatch.setattr(vector_search, "_index_signature", None)
    monkeypatch.setattr(vector_search, "_index", None)
    monkeypatch.setattr(vector_search, "_assets", None)

    first = vector_search.search(Image.new("RGB", (4, 4)), image_type="target", threshold=0, limit=1)
    second = vector_search.search(Image.new("RGB", (4, 4)), image_type="target", threshold=0, limit=1)

    assert first["matches"][0]["index_position"] == 90
    assert second["matches"][0]["index_position"] == 90
    assert index.sizes == [32, 64, 100, 32, 64, 100]
    assert len(reads) == 1

    manifest_path.write_text(json.dumps({
        "model": vector_search.MODEL,
        "pretrained": vector_search.PRETRAINED,
        "assets": assets,
        "updated": True,
    }), encoding="utf-8")
    vector_search.search(Image.new("RGB", (4, 4)), image_type="target", threshold=0, limit=1)
    assert len(reads) == 2


def test_score_match_evidence_combines_visual_fingerprints_without_identity_probability():
    query = Image.new("RGB", (80, 60), (30, 120, 210))
    candidate = Image.new("RGB", (160, 120), (30, 120, 210))

    evidence = vector_search.score_match_evidence(
        query,
        candidate,
        0.91,
        query_sha256="same-file",
        candidate_sha256="same-file",
    )

    assert evidence["combined_score"] > 90
    assert evidence["match_category"] == "exact_or_near_exact"
    assert evidence["evidence"]["exact_file_bytes"] is True
    assert evidence["evidence"]["aspect_ratio_similarity"] == 1
    assert "not a probability" in evidence["score_method"]


def test_search_returns_combined_score_and_evidence_for_valid_authorized_asset(tmp_path, monkeypatch):
    import hashlib

    candidate_path = tmp_path / "candidate.png"
    candidate = Image.new("RGB", (80, 60), (30, 120, 210))
    candidate.save(candidate_path)
    candidate_bytes = candidate_path.read_bytes()
    assets = [{
        "collection_id": "authorized",
        "image_type": "target",
        "source_reference": "https://collection.example/item",
        "image_path": str(candidate_path),
        "authorization_status": "authorized",
        "consent_reference": "dataset-license-1",
        "sha256": hashlib.sha256(candidate_bytes).hexdigest(),
        "phash": vector_search._perceptual_hash(candidate),
    }]
    manifest_path = tmp_path / "assets.json"
    faiss_path = tmp_path / "assets.faiss"
    manifest_path.write_text(json.dumps({
        "model": vector_search.MODEL,
        "pretrained": vector_search.PRETRAINED,
        "assets": assets,
    }), encoding="utf-8")
    faiss_path.write_bytes(b"fake index")

    class OneItemIndex:
        ntotal = 1

        def search(self, _query, count):
            return np.array([[0.91]], dtype="float32")[:, :count], np.array([[0]], dtype="int64")[:, :count]

    monkeypatch.setitem(sys.modules, "faiss", SimpleNamespace(read_index=lambda _path: OneItemIndex()))
    monkeypatch.setattr(vector_search, "FAISS_PATH", faiss_path)
    monkeypatch.setattr(vector_search, "MANIFEST_PATH", manifest_path)
    monkeypatch.setattr(vector_search, "image_embedding", lambda _image: np.array([[1.0]], dtype="float32"))
    monkeypatch.setattr(vector_search, "_thumbnail", lambda _path: None)
    monkeypatch.setattr(vector_search, "_index_signature", None)
    monkeypatch.setattr(vector_search, "_index", None)
    monkeypatch.setattr(vector_search, "_assets", None)

    result = vector_search.search(
        candidate,
        threshold=0,
        limit=1,
        query_sha256=hashlib.sha256(candidate_bytes).hexdigest(),
    )

    assert result["matches"][0]["combined_score"] > 95
    assert result["matches"][0]["match_category"] == "exact_or_near_exact"
    assert result["matches"][0]["evidence"]["exact_file_bytes"] is True
    assert result["matches"][0]["source_reference"] == "https://collection.example/item"
