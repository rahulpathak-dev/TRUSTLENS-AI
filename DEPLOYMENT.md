# Docker deployment and production operations

This runbook covers a single-host Docker Compose deployment with Caddy issuing and renewing HTTPS certificates. It is a small self-hosted deployment pattern, not a substitute for a managed database, private object storage, centralized monitoring, or a reviewed high-availability architecture.

## What is included

- FastAPI API image with OpenCLIP and FAISS; database migrations run before API startup.
- Next.js standalone production image, running as an unprivileged user.
- PostgreSQL and Redis on the Compose network with persistent named volumes and health checks.
- Optional Celery worker for queued visual searches. It runs one process to limit model memory.
- Caddy reverse proxy for HTTPS at the application and API domains. Only Caddy publishes internet-facing ports.
- Optional Google Cloud Vision Web Detection adapter for public-web image matches; disabled by default and gated by explicit per-search consent.
- API and web ports are loopback-only for local debugging. PostgreSQL and Redis have no published host ports.

The Compose stack keeps user uploads, authorized index files, model downloads, database state, Redis state, and Caddy certificates in separate named volumes. These volumes are not backups.

## Requirements

- A Linux host with Docker Engine and the Docker Compose v2 plugin. Windows development is supported, but this deployment uses a Linux Docker engine.
- DNS A/AAAA records for the application and API hostnames pointing to this host.
- Inbound TCP ports 80 and 443 open. UDP 443 is optional and enables HTTP/3.
- Enough disk for PostgreSQL, uploads, the authorized dataset/index, model cache, Redis, and backups. OpenCLIP weights and FAISS indexes can be large.
- Memory sized for the OpenCLIP model plus API and database services. Keep the included worker concurrency at one; measure with the actual dataset and host before increasing it.

## Configure production

Run these commands from the repository root. Create a private environment file; do not commit it:

```powershell
Copy-Item .env.production.example .env.production
```

Edit `.env.production` and replace the example domains, database password, database URL, and application secret. Compose intentionally refuses to start while the database password or URL is empty; the API also requires a valid application secret. Keep `POSTGRES_PASSWORD` and the password in `DATABASE_URL` identical. Use URL-safe characters for the database password, or percent-encode reserved characters in `DATABASE_URL`. Set `CORS_ORIGINS` to the exact HTTPS application origin and `NEXT_PUBLIC_API_URL` to the HTTPS API origin.

Generate a URL-safe application secret in PowerShell:

```powershell
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$bytes = New-Object byte[] 48
$rng.GetBytes($bytes)
$secret = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
$rng.Dispose()
$secret
```

Use the printed value as `SECRET_KEY`. Generate a separate random database password and set it in both database fields. Restrict `.env.production` permissions to the deployment operator. The file is ignored by Git.

Verify DNS resolves correctly before starting Caddy. Caddy obtains and renews certificates automatically; certificate issuance fails if the hostnames do not resolve to this server or port 80/443 cannot be reached.

## Start the services

The API performs database migrations during startup. The production overlay forces the production environment and secure refresh cookies. The worker profile is required because production defaults to asynchronous visual search:

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile ai up -d --build
```

Inspect service health and startup output:

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile ai ps
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile ai logs --tail 100 api web worker caddy
```

Confirm `https://app.example.com`, `https://api.example.com/health`, `https://api.example.com/ready`, and `https://api.example.com/docs` using the configured hostnames. `/health` is a liveness check; `/ready` checks PostgreSQL and, when asynchronous search is enabled, Redis. The docs endpoint is public in this application; restrict it at the proxy or disable it before exposing a deployment that requires a private API schema.

To index an authorized collection, place its manifest and permitted files in `authorized/`, review [authorized/README.md](./authorized/README.md), then run:

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile ai exec api python -m app.index_collections /data/authorized/manifest.json
```

The model downloads its configured pretrained weights on first use unless the model cache volume is already populated. Review upstream model and dataset terms before enabling indexing.

### Optional public web provider

To enable Google Cloud Vision Web Detection, enable the API and billing in your Google Cloud project, configure Application Default Credentials for the API container, and set `PUBLIC_IMAGE_SEARCH_ENABLED=true` and `GOOGLE_CLOUD_PROJECT` in the private environment file. Mount the service-account credential file read-only through your deployment secret mechanism and set `GOOGLE_APPLICATION_CREDENTIALS` to its path inside the container; never copy credentials into the repository or environment template. Workload identity is preferred where available.

The provider receives the uploaded image only when an authenticated user accepts the separate search consent in the UI. Its provider terms and retention policy apply to that request. No Instagram, Facebook, X, or Pinterest search is performed by this integration.

## Updates and rollback

Before deploying an update, take and verify backups of PostgreSQL and required file volumes. Review migration changes and release notes. Then rebuild and recreate services:

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile ai up -d --build
```

Monitor API, worker, and proxy logs after rollout. Database migrations may not be backward-compatible; retain the prior image and a tested database restore path before upgrading. Rollback by redeploying the previous application image only when its schema is compatible with the migrated database; otherwise restore the corresponding database backup and file volumes together.

## Backups and recovery

Back up PostgreSQL and the `uploads`, `vector-index`, `model-cache`, and `caddy-data` volumes according to their recovery requirements. Database backups contain account data and search metadata; image volumes contain sensitive user and collection images. Encrypt backups, restrict access, set expiry, and test restoration regularly. Back up `authorized/` separately under the applicable license/consent controls. The model cache can generally be redownloaded, but that depends on upstream availability and terms.

For small deployments, a PostgreSQL dump can be made without publishing the database port:

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml exec -T db pg_dump -U trustlens trustlens
```

Redirect the output to an encrypted backup destination using the operator's approved backup tooling. Restore procedures must restore PostgreSQL and the matching image/index files consistently. Docker named volumes are persistent across container recreation but are not protected from host or disk loss.

## Security and operations checklist

- Use HTTPS only; production rejects `COOKIE_SECURE=false`. Keep API and web host ports loopback-only; publish only Caddy's 80/443.
- Use a unique `SECRET_KEY`, strong independent database credentials, least-privilege host access, and a protected `.env.production`.
- Set exact CORS origins, keep PostgreSQL and Redis private, and restrict `/docs` if the API schema is not intended to be public.
- Use managed PostgreSQL/Redis and private object storage for substantial or multi-host deployments. The included local volumes are single-host state.
- Rate limiting is process-local; it is not a shared distributed limiter. Do not horizontally scale the API until rate limits and other process-local state are moved to shared infrastructure.
- Configure and verify malware scanning if required by the deployment. If ClamAV is configured but unavailable, uploads fail closed; an unset scanner is explicitly not configured.
- The retention worker runs in the API process. Monitor it and verify expected deletion of database rows and files. Retention is not a substitute for backup expiry.
- Enable monitoring for disk capacity, container restarts, DB/Redis health, API errors, queue depth, worker memory, and certificate renewal. Do not log access tokens or image contents.
- Use only authorized image collections and retain their license/consent evidence. Similarity scores are not identity or provenance evidence.
- Keep public image search disabled unless the provider project, billing, credentials, privacy notice, and explicit-consent flow have been reviewed. Do not claim social-platform search without an authorized official adapter.
- The Compose database and service image tags are convenient defaults, not a patch-management strategy. Review and update base images and dependencies on a defined schedule.

## Managed frontend and API deployment (preparation only)

No service is deployed by this repository. For a separate managed deployment:

- Create a Vercel project with the repository's `frontend/` directory as its Root Directory and let Vercel detect Next.js. Set `NEXT_PUBLIC_API_URL` to the public HTTPS FastAPI origin before building; this value is embedded in the frontend build and must not contain credentials.
- Deploy FastAPI separately as a long-running container from `backend/Dockerfile`. The image applies Alembic migrations before starting Uvicorn and exposes `/health` for the platform health check. Set `APP_ENVIRONMENT=production`, `COOKIE_SECURE=true`, `SECRET_KEY`, `DATABASE_URL`, `CORS_ORIGINS`, and the documented upload/model configuration through the host's secret and environment settings.
- Use managed PostgreSQL and Redis for multi-instance deployments. Set `CORS_ORIGINS` to the exact Vercel production origin and any intentionally enabled preview origins. Avoid permissive wildcard origins with credentials.
- Provide durable private storage for `UPLOAD_DIR`, `AUTHORIZED_INDEX_DIR`, and model cache, or use a platform with persistent volumes. This repository has no production S3/object-storage adapter; ephemeral container storage is not suitable for retained uploads or an indexed collection.
- Keep the authorized image collection and model/data licensing evidence under operator control. Use only a deployment-supported persistent index and never use unlicensed public-content scraping as a substitute.
- Public-web search remains disabled unless an operator configures Google Cloud Vision, billing, server-side Application Default Credentials, and the user consent flow. Social APIs and object storage are not implemented.

The PWA requires HTTPS (except on localhost). The service worker caches the public application shell and static assets only; it never caches authenticated API responses or private image uploads. Sign-in, uploads, and all searches require network access.

## Stop services

Stop containers while preserving persistent data:

```powershell
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.production.yml --profile ai down
```

Do not use `down --volumes` unless permanently deleting all persisted database, uploads, indexes, model cache, and certificates is intended.
