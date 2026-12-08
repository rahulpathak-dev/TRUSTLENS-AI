<div align="center">
## Live Demo
[Open TrustLens AI](## Live Demo
[Open TrustLens AI](https://trustlens-ai-delta-gold.vercel.app)

# TRUSTLENS AI

### Privacy-first visual intelligence for images you are authorized to analyze.

Understand image signals, compare against permitted collections, and optionally discover public webpages with provider-reported image matches.

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Next.js 14](https://img.shields.io/badge/Next.js-14-000000?logo=next.js&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Data-PostgreSQL-4169E1?logo=postgresql&logoColor=white)

</div>

> **Trust boundaries:** TRUSTLENS AI does not identify people, recognize faces, search personal profiles, or infer biographies. Visual similarity describes resemblance only; it is not evidence of shared identity, source, or authenticity.

## Product preview

| Landing page | Workspace dashboard |
|---|---|
| ![TRUSTLENS AI landing page](docs/screenshots/landing-page.png) | ![Workspace dashboard with synthetic sample activity](docs/screenshots/workspace-dashboard.png) |

<p align="center">
  <img src="docs/screenshots/image-analysis.png" alt="Analyze image screen with upload, authorized collection filters, and consent control" width="100%">
</p>

*Screenshots show the current frontend rendered locally. Workspace activity uses synthetic demo data and self-generated images from `authorized/synthetic-fixtures`; it is not connected to a production account or live collection index.*

## What it does

- **Analyze privately:** inspect image dimensions, format, EXIF metadata, SHA-256, perceptual hash, color distribution, and descriptive edge signals.
- **Search permitted collections:** rank authorized assets with OpenCLIP, perceptual-hash distance, crop-tolerant comparisons, and aspect-ratio evidence. The weighted review score is explicitly heuristic, not a probability.
- **Search the public web with consent:** optionally send an uploaded image to Google Cloud Vision Web Detection and return provider-reported full/partial matching pages with source links.
- **Review search coverage:** see which sources were actually queried, which are unconfigured or unavailable, and filter/sort owner-scoped results by source, match category, score, and discovery date.
- **Save results:** save a verified result snapshot to the owner-scoped saved-results list; deleting its search or account removes the saved record.
- **Export evidence:** download search-specific PDF reports with coverage, limitations, methods, evidence, and source links, or export results and coverage as CSV.
- **Install on mobile:** use the PWA app shell and browser-supported camera/gallery picker. Offline mode does not support sign-in, uploads, or searches.
- **Review responsibly:** save search history, generate reports, and use voluntary, human-reviewed verification and reporting workflows.
- **Control personal data:** export account data, configure retention, and delete images, search history, or an account.
- **Operate with guardrails:** consent-aware upload flow, role-protected admin routes, secure refresh sessions, and explicit limits on what image signals prove.

Similarity search returns no matches when an authorized index is not configured. Public web search is separately disabled by default and requires explicit per-search consent because the image is sent to Google Cloud. The repository's synthetic fixtures are safe test data, not a pre-indexed production collection. Instagram, Facebook, X, and Pinterest are not searched by this implementation.

## Architecture

```mermaid
flowchart LR
    Browser[Next.js web app] -->|HTTPS in production| Proxy[Caddy]
    Proxy --> Web[Next.js standalone server]
    Proxy --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Files[Private upload volume]
    API --> Index[OpenCLIP embeddings + FAISS index]
    API -->|explicit per-search consent| PublicWeb[Google Cloud Vision Web Detection]
    API -->|optional queued searches| Redis[(Redis)]
    Redis --> Worker[Single Celery AI worker]
    Worker --> DB
    Worker --> Index
```

Local Compose runs the API, web app, PostgreSQL, and Redis. Production adds Caddy-managed HTTPS and can enable the single-process AI worker. Uploads and indexes use local named volumes in this reference deployment; larger deployments should move to managed database and private object-storage services.

## Quick start with Docker

Requirements: Docker Desktop/Engine and Docker Compose v2.

```powershell
Copy-Item .env.example .env
```

Edit `.env` and replace the `SECRET_KEY`, `POSTGRES_PASSWORD`, and matching database-URL password placeholders with unique values. The `SECRET_KEY` must contain at least 32 characters. Then run:

```powershell
docker compose up --build
```

Open:

- Web app: <http://localhost:3000>
- API liveness: <http://localhost:8000/health>
- API readiness (database and enabled search queue): <http://localhost:8000/ready>
- API reference: <http://localhost:8000/docs>

The API applies database migrations at startup. Local database credentials in `.env.example` are for development only; never use them in production.

The installable PWA requires HTTPS outside `localhost`. Its service worker caches the app shell, hashed Next.js static assets, manifest, and icons only; it does not cache API responses or private uploaded images. The standard mobile image picker supports gallery selection, and the camera button requests the device camera where supported.

## Enable authorized visual search

Install or build the optional worker profile and index a manifest containing only images you have documented permission to use:

```powershell
docker compose --profile ai run --build --rm worker python -m app.index_collections /data/authorized/manifest.json
```

Every manifest entry must include `collection_id`, `image_path`, `source_reference`, `authorization_status: "authorized"`, and a `consent_reference`. Image paths must stay inside the manifest directory. See [authorized/README.md](./authorized/README.md) for the format and the synthetic fixture example. Review OpenCLIP model and pretrained-weight terms before deployment.

### Optional public image footprint search

The public-web integration uses the official [Google Cloud Vision Web Detection API](https://cloud.google.com/vision/docs/detecting-web). It returns provider-reported public pages with matching images; it does not search every social platform, provide a publisher/account identity field, or prove provenance. Each user must explicitly authorize sending an already-uploaded image before the request is made.

Authorized-collection scores combine normalized OpenCLIP cosine similarity (60%), crop-tolerant perceptual-hash similarity (30%), and aspect-ratio similarity (10%). A byte-identical file or pHash Hamming distance of at most 4 receives the exact/near-exact review label; a crop-tolerant distance of at most 4 can indicate a partial/cropped match; a combined score of at least 85 receives the high-similarity label. These are heuristics, not calibrated probabilities or proof. Dimensions and component evidence are shown; OCR overlap is marked unavailable because OCR matching is not configured. For public-web results, TrustLens does not download candidate images or invent a similarity score: the dashboard displays the provider-reported match type and source page as unverified evidence.

To enable it, enable the Vision API and billing for a Google Cloud project, configure Application Default Credentials for the API process, and set these server-side environment variables:

```text
PUBLIC_IMAGE_SEARCH_ENABLED=true
GOOGLE_CLOUD_PROJECT=your-google-cloud-project-id
```

In the Compose deployment, mount credentials through your deployment's secret mechanism and set `GOOGLE_APPLICATION_CREDENTIALS` to the in-container credential path; do not put credential JSON or access tokens in `.env` or source control. The provider is off by default. Instagram, Facebook, X, and Pinterest are reported as not integrated and are not queried. Add a separately authorized official provider adapter before making claims about those sources.

See [PROVIDER_INTEGRATIONS.md](./PROVIDER_INTEGRATIONS.md) for provider-specific setup, coverage semantics, and requirements for future adapters.

To exercise the genuine model and FAISS pipeline on the generated authorized fixtures:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\run_authorized_ai_smoke.py
```

The smoke test builds a temporary index and verifies that a transformed synthetic coast image retrieves the related fixture first. It does not create a persistent production index.

## Local development and tests

Backend, from `backend/`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
$env:SECRET_KEY = "replace-with-a-long-random-secret"
$env:APP_ENVIRONMENT = "test"
$env:COOKIE_SECURE = "false"
pytest
```

Install `requirements-ai.txt` as well to run the OpenCLIP/FAISS integration smoke test. Frontend, from `frontend/`:

```powershell
npm ci
npx tsc --noEmit
npm test
npm run test:e2e
```

The Playwright viewport checks cover 360, 390, 768, 1280, and 1440 CSS pixels. Install Chromium once with `npx playwright install chromium`.

## Production deployment

Use the production Compose overlay, Caddy HTTPS termination, a private production env file, and the operations checklist in [DEPLOYMENT.md](./DEPLOYMENT.md). Production requires `COOKIE_SECURE=true`, strong independent database credentials, exact CORS origins, working DNS, and valid HTTPS certificates. The production overlay intentionally refuses to start with empty database credentials.

This repository is a self-hosted reference deployment, not a high-availability or compliance-certified service. Before handling real user data, establish encrypted off-host backups and tested restoration, monitoring, patching, incident response, and an operational retention review. Rate limiting is currently process-local; do not horizontally scale the API until it uses shared rate-limit state.

## API surface

The versioned API includes:

| Area | Routes |
|---|---|
| Authentication | `/api/v1/auth/*` |
| Images and searches | `POST /api/v1/images/upload`, `POST /api/v1/search`, `GET /api/v1/search/{id}`, `/results`, `/results.csv`, `/coverage`, `/report`, `/report.pdf`, and consent-gated `/public-web` |
| Search history and saved results | `GET /api/v1/history`, `POST /api/v1/results/{result_id}/save`, `GET /api/v1/results/saved`, `DELETE /api/v1/results/saved/{saved_id}`, `DELETE /api/v1/search/{id}` |
| Forensics and reports | `/api/v1/forensics/*`, `/api/v1/reports/*` |
| Verification and reports | `/api/v1/verification/*`, `/api/v1/impersonation-reports` |
| Privacy and notifications | `/api/v1/privacy/*`, `DELETE /api/v1/account/data`, `/api/v1/notifications` |
| Administration | `/api/v1/admin/*` |

Interactive OpenAPI documentation is available at `/docs`. Restrict it at the production proxy if the schema should not be public.

## Repository map

```text
backend/app/                 FastAPI, auth, image analysis, search, retention
backend/migrations/          Alembic schema history
backend/tests/               API and behavior tests
backend/scripts/             Authorized OpenCLIP/FAISS smoke test
frontend/app/                Next.js UI and shared design system
frontend/public/             PWA service worker, offline page, and icons
frontend/e2e/                Playwright responsive checks
authorized/                  Authorized manifest and synthetic fixtures
docker-compose.yml           Local stack
docker-compose.production.yml Production overlay
Caddyfile                    HTTPS reverse proxy
DEPLOYMENT.md                Production operations runbook
PROVIDER_INTEGRATIONS.md     Actual provider setup and access boundaries
ARCHITECTURE.md              System design notes
DEVELOPMENT_STATUS.md        Implemented work and verification status
```

## Limitations

- Similarity is not identity or provenance. Forensic metadata and image statistics can be incomplete or produce false positives.
- Local review scores use configured visual evidence only; OCR is not used. Google web results have provider match types, not TrustLens-computed similarity scores. No social platforms are searched.
- Google web-detection results depend on that provider's index and API access. A missing result does not mean an image is absent from the web; each result must be checked at its linked source.
- Email verification/reset, payment processing, and production object storage require external integrations.
- Malware scanning is optional. When configured but unavailable, uploads fail closed; an unset scanner is explicitly not configured.
- The Compose deployment is single-host. Use managed services and a reviewed operational architecture for production scale.

For current implementation and validation notes, see [DEVELOPMENT_STATUS.md](./DEVELOPMENT_STATUS.md).
