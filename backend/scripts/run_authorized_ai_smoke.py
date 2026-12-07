"""Build and exercise OpenCLIP + FAISS on generated, authorized non-person images.

Run with the AI environment installed:
    python scripts/run_authorized_ai_smoke.py

The fixtures are generated locally, contain no people or third-party content, and
are retained under authorized/synthetic-fixtures for repeatable testing.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
DATASET = ROOT / "authorized" / "synthetic-fixtures"
MANIFEST = DATASET / "manifest.json"
COLLECTION = "trustlens-synthetic-fixtures-v1"


def _scene(kind: str) -> Image.Image:
    size = 384
    palettes = {
        "coast": ((93, 181, 220), (255, 203, 100), (28, 100, 142)),
        "mountain": ((130, 171, 213), (235, 191, 128), (45, 67, 94)),
        "garden": ((176, 216, 180), (243, 126, 133), (72, 120, 75)),
        "blocks": ((34, 43, 71), (120, 104, 214), (38, 171, 184)),
    }
    sky, accent, ground = palettes[kind]
    image = Image.new("RGB", (size, size), sky)
    draw = ImageDraw.Draw(image)
    if kind == "coast":
        draw.ellipse((260, 48, 330, 118), fill=accent)
        draw.rectangle((0, 210, size, size), fill=ground)
        for y in range(230, 370, 28):
            draw.arc((-30, y, 410, y + 42), 190, 350, fill=(149, 222, 226), width=5)
        draw.polygon([(0, 330), (105, 260), (160, 384), (0, 384)], fill=(213, 190, 140))
    elif kind == "mountain":
        draw.ellipse((265, 45, 320, 100), fill=accent)
        draw.polygon([(0, 300), (100, 95), (220, 300)], fill=(104, 126, 150))
        draw.polygon([(115, 300), (255, 68), (400, 300)], fill=(68, 91, 119))
        draw.polygon([(215, 300), (320, 145), (410, 300)], fill=(135, 119, 126))
        draw.polygon([(224, 118), (255, 68), (285, 119), (258, 108)], fill=(244, 239, 222))
        draw.rectangle((0, 300, size, size), fill=ground)
    elif kind == "garden":
        draw.rectangle((0, 245, size, size), fill=ground)
        for x, y, color in [(85, 145, accent), (190, 105, (247, 208, 84)), (295, 162, (165, 138, 223))]:
            draw.line((x, y + 20, x - 8, 310), fill=(43, 93, 57), width=9)
            for dx, dy in [(-18, 0), (0, -18), (18, 0), (0, 18), (-13, -13), (13, 13)]:
                draw.ellipse((x + dx - 15, y + dy - 15, x + dx + 15, y + dy + 15), fill=color)
            draw.ellipse((x - 10, y - 10, x + 10, y + 10), fill=(250, 220, 137))
    else:
        draw.rectangle((34, 42, 350, 342), outline=(227, 231, 247), width=5)
        draw.rounded_rectangle((58, 65, 188, 192), radius=18, fill=accent)
        draw.ellipse((215, 68, 325, 178), fill=(248, 175, 92))
        draw.polygon([(65, 290), (150, 210), (225, 292)], fill=(89, 205, 147))
        draw.rectangle((235, 218, 322, 310), fill=ground)
        for offset in range(0, 110, 22):
            draw.line((48, 365 - offset, 336, 365 - offset), fill=(210, 213, 232), width=2)
    # Small deterministic details make each image a useful embedding input.
    for n in range(12):
        x = (37 * n + 19) % size
        y = (61 * n + 31) % size
        draw.ellipse((x, y, x + 4, y + 4), fill=(245, 244, 224))
    return image.filter(ImageFilter.GaussianBlur(0.25))


def prepare_dataset() -> dict[str, Path]:
    DATASET.mkdir(parents=True, exist_ok=True)
    images: dict[str, Path] = {}
    entries = []
    for kind in ("coast", "mountain", "garden", "blocks"):
        path = DATASET / f"{kind}.png"
        _scene(kind).save(path, format="PNG", optimize=True)
        images[kind] = path
        entries.append({
            "collection_id": COLLECTION,
            "image_path": path.name,
            "source_reference": f"synthetic://trustlens-ai/authorized-test/{kind}",
            "image_type": "synthetic-scene",
            "uploaded_at": "2026-12-06T00:00:00Z",
            "authorization_status": "authorized",
            "consent_reference": "self-generated-synthetic-fixture-no-third-party-content",
        })
    MANIFEST.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    # Query is a mildly resized and color-shifted version of the indexed coast.
    query = ImageEnhance.Color(_scene("coast").resize((342, 342))).enhance(1.04)
    query.save(DATASET / "coast-query.jpg", format="JPEG", quality=91)
    return images


def main() -> int:
    images = prepare_dataset()
    with TemporaryDirectory(prefix="trustlens-ai-smoke-") as temporary:
        temp = Path(temporary)
        os.environ.setdefault("SECRET_KEY", "trustlens-ai-integration-test-secret-2026")
        os.environ["DATABASE_URL"] = f"sqlite:///{(temp / 'smoke.db').as_posix()}"
        os.environ["UPLOAD_DIR"] = str(temp / "uploads")
        os.environ["AUTHORIZED_INDEX_DIR"] = str(temp / "index")
        os.environ.setdefault("HF_HOME", str(BACKEND / ".model-cache"))
        os.environ.setdefault("TORCH_HOME", str(BACKEND / ".model-cache" / "torch"))
        os.environ.setdefault("OPENCLIP_MODEL", "ViT-B-32")
        os.environ.setdefault("OPENCLIP_PRETRAINED", "laion2b_s34b_b79k")
        sys.path.insert(0, str(BACKEND))

        from app.db import Base, engine
        from app import models  # noqa: F401
        from app.vector_search import build_index, search

        Base.metadata.create_all(bind=engine)
        count = build_index(MANIFEST, temp / "index")
        if count != len(images):
            raise AssertionError(f"Expected {len(images)} indexed items, got {count}")

        query_path = DATASET / "coast-query.jpg"
        with Image.open(query_path) as query:
            result = search(query, collection=COLLECTION, image_type="synthetic-scene", threshold=0.2, limit=4)
        if result["status"] != "complete" or not result["matches"]:
            raise AssertionError(f"OpenCLIP/FAISS search failed: {result}")
        top = result["matches"][0]
        if top["source_reference"] != "synthetic://trustlens-ai/authorized-test/coast":
            raise AssertionError(f"Expected the related coast scene first, received {top['source_reference']}")
        if len(result["query_embedding"]) < 128:
            raise AssertionError("Expected a real model embedding vector")

        filtered = search(query, collection=COLLECTION, image_type="not-a-real-type", threshold=-1, limit=4)
        if filtered["matches"]:
            raise AssertionError("Search filters returned entries that do not match the requested image type")
        print(json.dumps({"status": "passed", "model": result["model"], "indexed": count,
                          "embedding_dimensions": len(result["query_embedding"]),
                          "top_source": top["source_reference"], "cosine_score": top["score"],
                          "filtered_result_count": len(filtered["matches"]),
                          "dataset": str(DATASET)}, indent=2))
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
