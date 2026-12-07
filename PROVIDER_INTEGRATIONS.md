# Provider integrations

TrustLens reports only sources that its configured adapters actually call. It does not scrape search engines or social platforms, bypass access controls, or infer the identity of people in images.

## Current provider status

| Provider/source | Status | Data returned |
|---|---|---|
| Authorized image collections | Available when an operator indexes a permitted manifest | Local OpenCLIP and perceptual-hash review signals, source references, and evidence |
| Google Cloud Vision Web Detection | Optional, disabled by default | Provider-reported public pages and full/partial match types; no independently calculated TrustLens score |
| Instagram, Facebook, X, Pinterest | Not integrated | No requests are made and no results are shown as searched |
| OCR overlap and object storage | Not implemented | No OCR search or S3-compatible storage integration is active |

## Google Cloud Vision Web Detection

This adapter is a public-web discovery lead, not a universal reverse-image search. It does not establish that a page contains the same original file, and it does not return a guaranteed publisher/account name.

1. Obtain access to the official Vision API in a Google Cloud project and review its current terms, data handling, quotas, and billing.
2. Provide credentials to the backend using Application Default Credentials or the deployment platform's workload identity. Do not put credential files, access tokens, or API keys in the frontend or commit them to the repository.
3. Configure the backend environment:

   ```text
   PUBLIC_IMAGE_SEARCH_ENABLED=true
   GOOGLE_CLOUD_PROJECT=your-project-id
   ```

4. Confirm the deployment's privacy notice describes the external transfer and that the UI's separate per-search consent is present.
5. Verify the provider catalog and search coverage after configuration. A provider is marked searched only when its adapter returns a completed search; unconfigured and failed sources remain distinct.

No live provider call is made by tests. The adapter is disabled by default; enabling it may incur provider charges and requires operator approval.

## Authorized image collections

Collection search operates on assets supplied by the operator under documented authorization. Each manifest entry must identify its collection, image path, public/source reference, authorization status, and consent/license reference. Paths are constrained to the manifest directory. See [authorized/README.md](./authorized/README.md) and the indexing command in [DEPLOYMENT.md](./DEPLOYMENT.md).

The search index uses OpenCLIP vectors and image-content comparisons. It does not generate face embeddings or identify people. Scores and categories are heuristic review signals rather than probabilities of identity, ownership, authenticity, or provenance. Dataset permissions and model-weight terms must be reviewed independently.

## Future providers

Before adding another source, require a documented official API or licensed dataset, approved use case, access credentials held server-side, data-retention/privacy review, explicit consent if an image leaves TrustLens, bounded timeouts and response sizes, source URL validation, coverage reporting, and tests for success, disabled, and failure states. Do not advertise a provider as searched until its adapter has actually returned results.

Meta Content Library and other restricted programs are not universal public reverse-image APIs. Do not add social integrations based on scraping, private-account access, or keyword-only results presented as exact image matches.
