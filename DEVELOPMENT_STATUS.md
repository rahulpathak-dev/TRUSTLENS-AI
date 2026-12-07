# Development Status

Updated: 2026-12-07

## Implemented

- Inspected the existing app and added architecture and phased implementation documents.
- Added UUID SQLAlchemy models for the requested product entities, ownership relationships, indexes, constraints, timestamps, and soft deletion fields.
- Added Alembic configuration and an initial migration that archives the previous integer schema before creating the UUID schema.
- Added versioned authentication, image, search, forensics, verification, report, privacy, notification, and protected admin routes. Legacy API paths remain for the existing client.
- Added hashed refresh sessions, Argon2 password hashing, role gates, ownership checks, cookie logout/refresh handling, per-process rate limits, request IDs, and security response headers.
- Added private upload checks, optional ClamAV scanning, image forensic signals, authorized-manifest validation, OpenCLIP embedding/index tooling, FAISS similarity lookup, and PDF generation.
- Added a transparent local-result review score combining normalized OpenCLIP cosine, crop-tolerant pHash distance, and aspect-ratio similarity; categories and component evidence are persisted. OCR overlap is explicitly marked as not configured.
- Bounded image-statistics working images to 1024px per side, cached the loaded FAISS index by file signature, and made filtered searches expand result windows only when needed.
- Reduced duplicate-detection query memory by selecting only IDs and perceptual hashes, streamed in batches instead of loading complete analysis records.
- Added consent-based verification, human-reviewed impersonation reporting, moderator status actions, and audit records.
- Added retention preferences, personal-data export, image/search/account deletion, notifications, and an interactive privacy center.
- Added an optional Celery visual-search worker service. Local mode remains synchronous; Compose's `ai` profile queues image searches through Redis and lets a single worker lazily load OpenCLIP.
- New registrations cannot self-assign elevated roles from an unverified email address. Initial administrator provisioning is an operator-only CLI action; administrator UI can assign moderator roles.
- Fixed retention cleanup candidate selection so the configured 7–365 day window is applied, and added regression tests for short-window deletion and role assignment.
- Added responsive viewport Playwright checks and backend API/security tests.
- Updated Docker migration startup, repository ignore rules, architecture notes, and setup documentation.
- Prepared single-host production Compose deployment with Caddy-managed HTTPS, private database/Redis ports, loopback-only debug ports, persistent Redis, required production DB credentials, and a standalone non-root Next.js runtime image.
- Added production environment template and an operator deployment runbook covering DNS/TLS, startup, authorized collection indexing, updates/rollback, backups, and operational security checks.
- Added an opt-in Google Cloud Vision Web Detection adapter, explicit per-search user consent, provider-result persistence, provider coverage reporting, unified result filters/sorting, and public-result source links. Provider results have no independently computed TrustLens score and are marked unverified; social providers remain explicitly not integrated.
- Added owner-scoped search history, saved-result persistence/export/deletion, match-evidence database fields, a search-report endpoint, and the 0003 Alembic migration.
- Added owner-scoped search PDF and CSV downloads. PDF reports include retained private-upload previews, source coverage, provider limitations, result evidence and source links; CSV spreadsheet cells are protected against formula injection.
- Added an installable Next.js PWA manifest, generated icons, an offline page and service worker. It caches the public app shell and static assets only, displays network limitations, supports browser installation, and provides a mobile camera picker alongside the existing photo/file picker.
- Replaced the local database password sample in `.env.example` with explicit placeholders and documented Vercel/FastAPI hosting boundaries, PWA behavior, and current provider setup in `PROVIDER_INTEGRATIONS.md`.
- Updated the standalone frontend container to include `public/` assets so PWA files are served in the Docker image.

## External integrations / not configured

- Visual similarity requires a permitted dataset, valid manifest, OpenCLIP weights, and a built FAISS index. The API reports `not_configured` when absent.
- OCR overlap is not configured. Public web search only returns provider-reported match types; it does not fetch candidate images to calculate a separate score.
- Email verification and password reset require an email provider and token-delivery workflow; current endpoints return HTTP 501 until configured.
- Payment processing is not connected. Pricing is informational only.
- ClamAV is optional. If configured but unreachable, uploads fail closed; when unconfigured, scanner status is explicitly `not_configured`.
- Object storage uses private local volumes in the provided development stack; no production S3 adapter is present.

## Known implementation gaps

- Forensics and PDF generation still execute in the API process. The optional Celery worker handles visual searches only.
- Rate limiting currently uses in-memory counters and is only correct for a single API process; use a shared Redis limiter before scaling horizontally.
- Some pre-existing client paths still use compatibility endpoints. API versioning is available, but the entire client has not been migrated to it.
- Admin collection management currently reports authorized index state; index rebuilds are performed by the secured operator command.
- Database backup/restore, TLS termination, production S3, central observability, and an operational retention review are deployment tasks.

## Verification status

- Backend suite: **22 passed** using SQLite, including owner-scoped search PDF/CSV exports, formula-safe CSV cells, empty-search reporting, provider coverage, saved-result ownership/deletion, and consent checks.
- Alembic migration: **passed** against SQLite through upgrade, downgrade to `0002`, and re-upgrade; current revision is `0003_match_evidence_saved_results`.
- Frontend TypeScript check: **passed**. Vitest: **5 passed**, including checks that the PWA service worker does not intercept authenticated API reads, uploads, or cross-origin API requests.
- Google Cloud Vision Web Detection was verified with mocked credentials and an HTTP response. A live provider request remains unverified because no deployment project credentials are configured.
- Python syntax compilation: **passed**.
- Docker Compose local and production merged configurations: **validated**. Image builds and service startup remain **unverified** because the Docker Linux daemon is unreachable.
- Local FastAPI startup smoke check: **passed**; `/health` and `/openapi.json` returned HTTP 200.
- Authorized AI integration smoke test: **passed** with the generated synthetic fixture manifest, OpenCLIP `ViT-B-32/laion2b_s34b_b79k`, and FAISS; indexed 4 assets, produced 512-dimensional embeddings, ranked the transformed coast query first (cosine 0.9586), and returned no results for a nonmatching image-type filter.
- Docker API image now shares the OpenCLIP/FAISS runtime with the optional worker, enabling the documented synchronous search mode when an authorized index is mounted.
- Production frontend build: attempted but blocked because Next.js cannot load the host's Windows SWC binary (`not a valid Win32 application`); adding Next's official WASM package did not resolve Next 14's loader path on this host.
- Playwright was attempted; its web server exits on the same Windows SWC binary load failure before browser tests can run.
- TypeScript check and frontend Vitest suite pass. ESLint is not configured in the current dependency installation; `npm run lint` prompts interactively. Installing ESLint dependencies could not complete in this restricted network environment.
- This change adds no database schema, so no migration was required. The search PDF/CSV endpoints and PWA assets have not been deployed; live install behavior still needs browser verification over HTTPS.
- Backend uses a lifespan handler. One upstream Starlette TestClient deprecation warning remains; it does not affect test results.

The project is not acceptance complete until the frontend production build, Playwright checks, Redis-backed worker delivery, and full Docker startup have passed in a supported environment.
