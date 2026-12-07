import base64
import json
from io import BytesIO

import google.auth
from PIL import Image

from app import public_search
from app.config import settings
from app.public_search import MAX_INLINE_IMAGE_BYTES, normalize_web_detection, provider_catalog, search_public_web


def test_web_detection_normalizes_page_links_and_match_evidence():
    items = normalize_web_detection({
        "pagesWithMatchingImages": [
            {
                "url": "https://publisher.example/article",
                "pageTitle": "<b>Public</b> &amp; useful",
                "fullMatchingImages": [{"url": "https://cdn.example/full.jpg"}],
                "partialMatchingImages": [{"url": "javascript:alert(1)"}],
            },
            {"url": "https://publisher.example/article", "pageTitle": "Duplicate"},
            {"url": "javascript:alert(1)", "pageTitle": "Unsafe link"},
            {
                "url": "https://other.example/post",
                "partialMatchingImages": [{"url": "https://cdn.example/partial.jpg"}],
            },
        ]
    })

    assert len(items) == 2
    assert items[0]["page_title"] == "Public & useful"
    assert items[0]["match_type"] == "full"
    assert items[0]["matching_image_urls"] == ["https://cdn.example/full.jpg"]
    assert items[1]["match_type"] == "partial"
    assert items[0]["provider"] == "google_cloud_vision_web_detection"


def test_public_search_is_disabled_by_default_and_social_sources_are_not_searched(monkeypatch):
    monkeypatch.setattr(settings, "public_image_search_enabled", False)
    monkeypatch.setattr(settings, "google_cloud_project", None)

    catalog = provider_catalog()
    result = search_public_web(b"image-bytes")

    assert catalog["providers"][0]["status"] == "not_configured"
    assert all(provider["status"] == "not_integrated" for provider in catalog["providers"][1:])
    assert result["status"] == "not_configured"
    assert result["items"] == []
    assert "No external request was made" in result["message"]


def test_public_search_uses_authenticated_vision_web_detection_request(monkeypatch):
    monkeypatch.setattr(settings, "public_image_search_enabled", True)
    monkeypatch.setattr(settings, "google_cloud_project", "vision-project")
    calls = []

    class Credentials:
        token = None

        def refresh(self, request):
            self.token = "test-access-token"

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps({"responses": [{"webDetection": {"pagesWithMatchingImages": [{
                "url": "https://public.example/image",
                "pageTitle": "Public page",
                "fullMatchingImages": [{"url": "https://cdn.example/image.jpg"}],
            }]}}]}).encode()

    credentials = Credentials()
    monkeypatch.setattr(
        google.auth,
        "default",
        lambda **kwargs: (credentials, "vision-project"),
    )

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        return Response()

    monkeypatch.setattr(public_search, "urlopen", fake_urlopen)
    result = search_public_web(b"authorized image bytes")

    assert result["status"] == "complete"
    assert result["items"][0]["source_url"] == "https://public.example/image"
    assert len(calls) == 1
    request, timeout = calls[0]
    request_body = json.loads(request.data)
    assert request.full_url == public_search.VISION_ANNOTATE_URL
    assert request.get_header("Authorization") == "Bearer test-access-token"
    assert request.get_header("X-goog-user-project") == "vision-project"
    assert timeout == 15
    assert request_body["requests"][0]["features"] == [{"type": "WEB_DETECTION", "maxResults": 10}]
    assert request_body["requests"][0]["image"]["content"] == base64.b64encode(b"authorized image bytes").decode()


def test_large_provider_image_is_resized_below_inline_json_limit():
    source = BytesIO()
    Image.new("RGB", (32, 32), (120, 80, 40)).save(source, format="PNG")

    prepared = public_search._prepare_inline_image(source.getvalue() + b"\0" * (MAX_INLINE_IMAGE_BYTES + 1))

    assert prepared is not None
    assert len(prepared) <= MAX_INLINE_IMAGE_BYTES
    with Image.open(BytesIO(prepared)) as image:
        assert image.format == "JPEG"
