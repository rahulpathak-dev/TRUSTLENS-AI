"""Adapters for explicitly authorized public image-search APIs."""
import base64
import hashlib
import html
import json
import logging
import re
import socket
from datetime import datetime, timezone
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from PIL import Image, ImageOps, UnidentifiedImageError

from .config import settings

logger = logging.getLogger(__name__)
VISION_ANNOTATE_URL = "https://vision.googleapis.com/v1/images:annotate"
MAX_RESULTS = 10
MAX_RESPONSE_BYTES = 1_000_000
MAX_INLINE_IMAGE_BYTES = 7_000_000


def provider_catalog() -> dict:
    enabled = settings.public_image_search_enabled and bool(settings.google_cloud_project)
    return {
        "providers": [
            {
                "id": "google_cloud_vision_web_detection",
                "category": "public_web",
                "status": "enabled" if enabled else "not_configured",
                "message": "Credentials are validated when a search is requested." if enabled else None,
                "requires_explicit_image_consent": True,
            },
            *[
                {
                    "id": provider,
                    "category": "social",
                    "status": "not_integrated",
                    "message": "No authorized provider integration is configured; this source is not searched.",
                }
                for provider in ("instagram", "facebook", "x", "pinterest")
            ],
        ]
    }


def _http_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value


def normalize_web_detection(web_detection: dict) -> list[dict]:
    """Keep only provider-reported public pages and their match evidence."""
    items: list[dict] = []
    seen: set[str] = set()
    pages = web_detection.get("pagesWithMatchingImages", [])
    if not isinstance(pages, list):
        return items
    for page in pages:
        if not isinstance(page, dict):
            continue
        source_url = _http_url(page.get("url"))
        if not source_url or source_url in seen:
            continue
        seen.add(source_url)
        full_matches = _image_urls(page.get("fullMatchingImages"))
        partial_matches = _image_urls(page.get("partialMatchingImages"))
        if full_matches:
            match_type = "full"
        elif partial_matches:
            match_type = "partial"
        else:
            match_type = "page_match"
        title = page.get("pageTitle")
        if isinstance(title, str):
            title = html.unescape(re.sub(r"<[^>]*>", "", title))[:500]
        else:
            title = None
        item_id = hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:24]
        items.append({
            "id": item_id,
            "source_url": source_url,
            "page_title": title,
            "publisher_name": None,
            "match_type": match_type,
            "matching_image_urls": full_matches + partial_matches,
            "provider": "google_cloud_vision_web_detection",
            "discovered_at": datetime.now(timezone.utc).isoformat(),
        })
        if len(items) >= MAX_RESULTS:
            break
    return items


def _image_urls(matches: object) -> list[str]:
    if not isinstance(matches, list):
        return []
    return [
        url for match in matches
        if isinstance(match, dict) and (url := _http_url(match.get("url")))
    ][:5]


def _prepare_inline_image(image_bytes: bytes) -> bytes | None:
    if len(image_bytes) <= MAX_INLINE_IMAGE_BYTES:
        return image_bytes
    try:
        with Image.open(BytesIO(image_bytes)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((4096, 4096))
            for quality in (90, 85, 80, 75, 70, 65, 60):
                output = BytesIO()
                image.save(output, format="JPEG", quality=quality, optimize=True)
                if output.tell() <= MAX_INLINE_IMAGE_BYTES:
                    return output.getvalue()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        return None
    return None


def _unavailable(message: str) -> dict:
    return {
        "status": "unavailable",
        "provider": "google_cloud_vision_web_detection",
        "items": [],
        "message": message,
    }


def search_public_web(image_bytes: bytes) -> dict:
    if not settings.public_image_search_enabled or not settings.google_cloud_project:
        return {
            "status": "not_configured",
            "provider": "google_cloud_vision_web_detection",
            "items": [],
            "message": "Public web search is not configured for this deployment. No external request was made.",
        }
    inline_image = _prepare_inline_image(image_bytes)
    if inline_image is None:
        return _unavailable("This image could not be prepared within the provider's request-size limit.")

    try:
        import google.auth
        from google.auth.exceptions import DefaultCredentialsError, RefreshError, TransportError
        from google.auth.transport.requests import Request as GoogleAuthRequest
    except ImportError:
        return _unavailable("Google authentication support is not installed on this server.")
    try:
        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
            quota_project_id=settings.google_cloud_project,
        )
        credentials.refresh(GoogleAuthRequest())
    except DefaultCredentialsError:
        return _unavailable("Google Application Default Credentials are not configured.")
    except (RefreshError, TransportError):
        logger.warning("Google Cloud credentials could not be refreshed")
        return _unavailable("Google Cloud credentials could not be refreshed.")

    body = json.dumps({
        "requests": [{
            "image": {"content": base64.b64encode(inline_image).decode("ascii")},
            "features": [{"type": "WEB_DETECTION", "maxResults": MAX_RESULTS}],
        }]
    }).encode("utf-8")
    request = Request(
        VISION_ANNOTATE_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {credentials.token}",
            "x-goog-user-project": settings.google_cloud_project,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            response_body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(response_body) > MAX_RESPONSE_BYTES:
            return _unavailable("The public search provider returned an oversized response.")
        payload = json.loads(response_body)
    except HTTPError as exc:
        logger.warning("Google Cloud Vision returned HTTP status %s", exc.code)
        return _unavailable(f"Google Cloud Vision rejected the request (HTTP {exc.code}).")
    except (URLError, TimeoutError, socket.timeout):
        logger.warning("Google Cloud Vision request failed or timed out")
        return _unavailable("Google Cloud Vision could not be reached. Please try again later.")
    except json.JSONDecodeError:
        logger.warning("Google Cloud Vision returned invalid JSON")
        return _unavailable("Google Cloud Vision returned an invalid response.")

    if not isinstance(payload, dict):
        return _unavailable("Google Cloud Vision returned an invalid response.")
    responses = payload.get("responses", [])
    if not responses:
        return _unavailable("Google Cloud Vision returned no annotation response.")
    if not isinstance(responses[0], dict):
        return _unavailable("Google Cloud Vision returned an invalid response.")
    provider_error = responses[0].get("error", {})
    if isinstance(provider_error, dict) and provider_error.get("message"):
        logger.warning("Google Cloud Vision annotation failed with code %s", provider_error.get("code"))
        return _unavailable("Google Cloud Vision could not process this image.")
    web_detection = responses[0].get("webDetection", {})
    if not isinstance(web_detection, dict):
        web_detection = {}
    items = normalize_web_detection(web_detection)
    return {
        "status": "complete",
        "provider": "google_cloud_vision_web_detection",
        "searched_at": datetime.now(timezone.utc).isoformat(),
        "items": items,
        "message": None if items else "The provider returned no public pages with matching images.",
        "limitations": "Provider-reported image matches are leads, not proof of identity, ownership, authenticity, or provenance.",
    }
