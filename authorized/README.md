# Authorized collection inputs

Place only images you are permitted to index in this folder and create `manifest.json`. The index builder rejects entries without `authorization_status: "authorized"` and a `consent_reference`. Every image path must resolve under this folder. Do not add faces or personal identity datasets for identification; visual similarity is not identity matching.

Example manifest:

```json
[
  {
    "collection_id": "licensed-catalog-2026",
    "image_path": "catalog/item-001.jpg",
    "source_reference": "https://catalog.example/items/item-001",
    "image_type": "product",
    "uploaded_at": "2026-01-14T10:00:00Z",
    "authorization_status": "authorized",
    "consent_reference": "license-agreement-42"
  }
]
```

Build from the API container with `python -m app.index_collections /data/authorized/manifest.json`. OpenCLIP pretrained weights are fetched by OpenCLIP on first indexing unless already cached; review the model and its upstream dataset terms before deployment.

## Genuine AI smoke test

The repository includes `backend/scripts/run_authorized_ai_smoke.py`, which generates four simple non-person synthetic illustrations and a consent/license manifest under `authorized/synthetic-fixtures/`. The test uses OpenCLIP to embed those generated images, builds a real FAISS index, and searches with a resized/color-shifted query image. The generated fixtures are self-created test data, not a production collection. Run it from `backend/` after installing `requirements-ai.txt`:

```powershell
.\.venv\Scripts\python.exe scripts\run_authorized_ai_smoke.py
```
