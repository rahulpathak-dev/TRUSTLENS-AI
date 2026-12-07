# TRUSTLENS AI Architecture

## Boundaries

- **Web client:** Next.js App Router. Public landing page, authenticated workspace, and administrator/moderator review views. The client calls versioned FastAPI routes and never accesses storage directly.
- **API:** FastAPI `/api/v1`, Pydantic validation, request IDs, rate limits, and role/ownership checks at every protected route.
- **Persistence:** PostgreSQL via SQLAlchemy 2.x and Alembic. UUID primary keys, normalized entities, foreign keys, unique constraints, timestamps, and soft deletion for user-owned history.
- **Image pipeline:** private upload storage -> signature/decode validation -> Pillow/OpenCV forensic analysis -> OpenCLIP normalized embedding -> FAISS search over explicitly authorized collections. Top candidates receive a weighted review score using OpenCLIP, crop-tolerant perceptual hashing, and aspect ratio; it is not a probability. The API reports unavailable when no valid index exists.
- **Async work:** Optional Redis/Celery worker for model-backed visual searches. Synchronous search remains the local default; forensics and PDF generation still run in the API process.
- **Storage:** local private volume in development; private S3-compatible storage is a production adapter. Retention cleanup removes images and their search embeddings/results/reports.
- **Integrations:** Google Cloud Vision Web Detection is an optional, explicit-consent public-web provider; its provider-reported match types are shown without a fabricated TrustLens score or downloaded third-party thumbnails. A per-search coverage response distinguishes sources actually searched, unavailable, unconfigured, and not integrated. Instagram, Facebook, X, and Pinterest are not queried unless a future official, authorized provider adapter is implemented.

## Entity relationships

`User 1:1 UserProfile`; `User 1:N UserSession, UploadedImage, VisualSearch, SavedSearchResult, ForensicAnalysis, VerificationRequest, ImpersonationReport, GeneratedReport, Notification, AuditLog, Subscription, PaymentRecord`; `ImageCollection 1:N ImageEmbedding`; `UploadedImage 1:N ImageEmbedding, VisualSearch, ForensicAnalysis`; `VisualSearch 1:N ImageMatch, SavedSearchResult`; `ImageEmbedding 1:N ImageMatch`; `User 1:N AuditLog` (actor and subject references are explicit).

## Trust and safety invariants

- Search manifests require an authorization state and a consent/license reference. Search never infers identity or searches social profiles.
- Public web search is disabled by default. An authenticated owner must separately authorize sending an uploaded image to the configured provider; only provider-reported public source pages are shown.
- Similarity is visual resemblance only; local results include source, score components, category, method, and limitations. Public-web results preserve provider evidence and are marked unverified.
- Private images and verification evidence are owner/reviewer scoped. No public filesystem routes.
- Review statuses are human actions; no automated fraud conclusion or third-party contact.
- Deleting an upload removes its file, embedding, analysis, and dependent matches. Retention rules apply to all associated records.
- Passwords, raw refresh tokens, payment credentials, and unnecessary personal data are never stored.
