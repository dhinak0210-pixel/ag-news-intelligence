"""Comprehensive API, model service, security, and validation tests."""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.main import app, create_app, get_client_ip
from app.model_service import ModelNotLoadedError, ModelService, preprocess_text

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
METRICS_DATA = json.loads((MODELS_DIR / "metrics.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def reset_rate_limiter() -> Iterator[None]:
    """Reset the shared rate limiter storage before and after each test."""
    app.state.limiter.reset()
    yield
    app.state.limiter.reset()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    """Provide a TestClient running full FastAPI lifespan startup and shutdown."""
    with TestClient(app) as test_client:
        yield test_client


def test_health_endpoint_returns_loaded_model_and_metrics(client: TestClient) -> None:
    """GET /api/health reports loaded model metadata and real evaluation metrics."""
    response = client.get("/api/health")
    assert response.status_code == 200

    payload = response.json()
    assert payload["status"] == "healthy"
    assert payload["model_loaded"] is True
    assert payload["model_version"] == METRICS_DATA["model_version"]
    assert payload["model_type"] == METRICS_DATA["model_type"]
    assert payload["classes"] == ["World", "Sports", "Business", "Sci/Tech"]
    assert payload.get("git_commit") is None

    metrics = payload["metrics"]
    assert metrics["accuracy"] == pytest.approx(METRICS_DATA["metrics"]["accuracy"])
    assert metrics["macro_f1"] == pytest.approx(METRICS_DATA["metrics"]["macro_f1"])
    assert metrics["macro_precision"] == pytest.approx(
        METRICS_DATA["metrics"]["macro_precision"]
    )
    assert metrics["macro_recall"] == pytest.approx(
        METRICS_DATA["metrics"]["macro_recall"]
    )
    assert metrics["confusion_matrix"] == METRICS_DATA["metrics"]["confusion_matrix"]


@pytest.mark.parametrize(
    ("headline", "expected_category"),
    [
        (
            "United Nations Security Council meets for emergency peace talks in Geneva",
            "World",
        ),
        (
            "Manchester United wins Premier League match after dramatic late penalty goal",
            "Sports",
        ),
        (
            "Federal Reserve raises interest rates amid Wall Street inflation report",
            "Business",
        ),
        (
            "NASA launches new Mars rover equipped with advanced quantum imaging sensor",
            "Sci/Tech",
        ),
    ],
)
def test_predict_across_all_categories(
    client: TestClient, headline: str, expected_category: str
) -> None:
    """POST /api/predict classifies representative headlines across all 4 categories."""
    response = client.post("/api/predict", json={"headline": headline})
    assert response.status_code == 200

    payload = response.json()
    assert payload["headline"] == headline
    assert payload["predicted_category"] == expected_category
    assert payload["model_version"] == METRICS_DATA["model_version"]

    probs = payload["probabilities"]
    assert set(probs.keys()) == {"World", "Sports", "Business", "Sci/Tech"}
    assert all(0.0 <= value <= 1.0 for value in probs.values())
    assert sum(probs.values()) == pytest.approx(1.0, abs=1e-4)

    max_label = max(probs, key=lambda key: probs[key])
    assert payload["predicted_category"] == max_label
    assert payload["confidence"] == pytest.approx(probs[max_label], abs=1e-6)


def test_predict_strips_surrounding_whitespace(client: TestClient) -> None:
    """Leading and trailing whitespace is stripped before validation and inference."""
    response = client.post(
        "/api/predict", json={"headline": "   Apple launches M4 chip   "}
    )
    assert response.status_code == 200

    payload = response.json()
    assert payload["headline"] == "Apple launches M4 chip"
    assert set(payload["probabilities"].keys()) == {
        "World",
        "Sports",
        "Business",
        "Sci/Tech",
    }


def test_predict_accepts_min_and_max_length_boundaries(client: TestClient) -> None:
    """Boundary headline lengths of 5 and 500 chars after stripping succeed."""
    min_response = client.post("/api/predict", json={"headline": "  abcde  "})
    assert min_response.status_code == 200
    assert min_response.json()["headline"] == "abcde"

    max_text = "a" * 500
    max_response = client.post(
        "/api/predict", json={"headline": f"  {max_text}  "}
    )
    assert max_response.status_code == 200
    assert max_response.json()["headline"] == max_text


@pytest.mark.parametrize(
    "invalid_payload",
    [
        {"headline": ""},
        {"headline": "     "},
        {"headline": "\t\n   "},
        {"headline": "Hi"},
        {"headline": "abcd"},
        {"headline": "  abcd  "},
        {"headline": "a" * 501},
        {},
        {"headline": None},
        {"headline": 12345},
    ],
)
def test_predict_validation_errors_return_422_json(
    client: TestClient, invalid_payload: dict
) -> None:
    """Invalid inputs fail Pydantic validation and return HTTP 422 JSON."""
    response = client.post("/api/predict", json=invalid_payload)
    assert response.status_code == 422

    body = response.json()
    assert isinstance(body, dict)
    assert "detail" in body


def test_predict_malformed_json_returns_422_json(client: TestClient) -> None:
    """Malformed JSON request body returns HTTP 422 JSON cleanly."""
    response = client.post(
        "/api/predict",
        content=b"{not-valid-json",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert "detail" in response.json()


def test_preprocess_text_and_punctuation_only_headline(client: TestClient) -> None:
    """Preprocessing cleans AG News artifacts and punctuation-only input stays safe."""
    cleaned = preprocess_text(
        "UN\\talks #39;resume#39; &amp; <b>update</b> https://example.com!"
    )
    assert cleaned == "un talks resume update"

    response = client.post("/api/predict", json={"headline": "....."})
    assert response.status_code == 200
    probs = response.json()["probabilities"]
    assert sum(probs.values()) == pytest.approx(1.0, abs=1e-4)


def test_model_service_raises_when_artifacts_missing(tmp_path: Path) -> None:
    """ModelService raises ModelNotLoadedError when artifacts are missing."""
    service = ModelService(model_dir=tmp_path)
    assert service.is_loaded is False

    with pytest.raises(ModelNotLoadedError, match="Missing model artifact"):
        service.load()

    with pytest.raises(ModelNotLoadedError):
        service.predict("Apple launches new laptop")

    # Partial artifacts (only metrics.json) should still fail cleanly.
    (tmp_path / "metrics.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ModelNotLoadedError, match="vectorizer.joblib"):
        service.load()


def test_app_handles_missing_artifacts_with_degraded_health_and_503_predict(
    tmp_path: Path,
) -> None:
    """Missing model artifacts keep /api/health alive and return HTTP 503 on /api/predict."""
    isolated_app = create_app(
        model_dir=tmp_path,
        limiter_instance=Limiter(key_func=get_remote_address),
    )
    with TestClient(isolated_app) as test_client:
        health_response = test_client.get("/api/health")
        assert health_response.status_code == 200
        health_body = health_response.json()
        assert health_body["status"] == "degraded"
        assert health_body["model_loaded"] is False
        assert health_body["model_version"] is None
        assert health_body["classes"] == []
        assert health_body["metrics"] == {}

        predict_response = test_client.post(
            "/api/predict", json={"headline": "Apple launches M4 chip"}
        )
        assert predict_response.status_code == 503
        assert "detail" in predict_response.json()


def test_predict_rate_limit_enforces_30_requests_per_minute() -> None:
    """30 requests/minute succeed and the 31st returns HTTP 429 JSON."""
    isolated_limiter = Limiter(key_func=get_remote_address)
    isolated_app = create_app(limiter_instance=isolated_limiter)

    with TestClient(isolated_app) as test_client:
        for idx in range(30):
            resp = test_client.post(
                "/api/predict",
                json={"headline": f"Apple announces new chip generation {idx}"},
            )
            assert resp.status_code == 200, f"Request {idx + 1} failed: {resp.text}"

        limited_resp = test_client.post(
            "/api/predict",
            json={"headline": "Apple announces chip generation overflow"},
        )
        assert limited_resp.status_code == 429
        assert limited_resp.json() == {
            "detail": "Rate limit exceeded. Please wait a moment and try again."
        }
        assert int(limited_resp.headers["Retry-After"]) >= 1
        assert limited_resp.headers["X-RateLimit-Limit"] == "30"
        assert limited_resp.headers["X-RateLimit-Remaining"] == "0"
        assert "X-RateLimit-Reset" in limited_resp.headers

        # Confirm reset restores capacity cleanly.
        isolated_limiter.reset()
        recovered_resp = test_client.post(
            "/api/predict",
            json={"headline": "Apple announces recovered chip generation"},
        )
        assert recovered_resp.status_code == 200


def test_cors_strict_allowed_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    """CORS allows configured origins and does not expose Access-Control for unknown ones."""
    with TestClient(app) as default_client:
        allowed = default_client.get(
            "/api/health", headers={"Origin": "http://localhost:5173"}
        )
        assert allowed.status_code == 200
        assert (
            allowed.headers.get("access-control-allow-origin")
            == "http://localhost:5173"
        )

        disallowed = default_client.get(
            "/api/health", headers={"Origin": "https://evil.example.com"}
        )
        assert disallowed.status_code == 200
        assert "access-control-allow-origin" not in disallowed.headers

    monkeypatch.setenv(
        "ALLOWED_ORIGINS", "https://news.example.com, https://staging.example.com"
    )
    custom_app = create_app(limiter_instance=Limiter(key_func=get_remote_address))
    with TestClient(custom_app) as custom_client:
        custom_allowed = custom_client.options(
            "/api/predict",
            headers={
                "Origin": "https://staging.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert custom_allowed.status_code == 200
        assert (
            custom_allowed.headers.get("access-control-allow-origin")
            == "https://staging.example.com"
        )

        old_origin = custom_client.get(
            "/api/health", headers={"Origin": "http://localhost:5173"}
        )
        assert "access-control-allow-origin" not in old_origin.headers


def test_frontend_dist_mounting_and_spa_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Static SPA assets mount cleanly at / without shadowing /api routes."""
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body>AG News SPA</body></html>", encoding="utf-8"
    )
    (dist_dir / "favicon.ico").write_bytes(b"ico-bytes")
    (assets_dir / "app.js").write_text("console.log('ag-news');", encoding="utf-8")

    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist_dir))
    spa_app = create_app(limiter_instance=Limiter(key_func=get_remote_address))

    with TestClient(spa_app) as spa_client:
        root_resp = spa_client.get("/")
        assert root_resp.status_code == 200
        assert "AG News SPA" in root_resp.text

        asset_resp = spa_client.get("/assets/app.js")
        assert asset_resp.status_code == 200
        assert "ag-news" in asset_resp.text

        favicon_resp = spa_client.get("/favicon.ico")
        assert favicon_resp.status_code == 200
        assert favicon_resp.content == b"ico-bytes"

        spa_route_resp = spa_client.get("/classifier/history")
        assert spa_route_resp.status_code == 200
        assert "AG News SPA" in spa_route_resp.text

        health_resp = spa_client.get("/api/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["model_loaded"] is True

        predict_resp = spa_client.post(
            "/api/predict", json={"headline": "Apple launches M4 chip"}
        )
        assert predict_resp.status_code == 200

        missing_api_resp = spa_client.get("/api/does-not-exist")
        assert missing_api_resp.status_code == 404
        assert missing_api_resp.json() == {"detail": "Not Found"}

        traversal_resp = spa_client.get("/%2e%2e/%2e%2e/etc/passwd")
        assert traversal_resp.status_code == 200
        assert "AG News SPA" in traversal_resp.text
        assert "root:" not in traversal_resp.text


def test_rate_limit_isolates_clients_via_x_forwarded_for() -> None:
    """Rate limiter extracts real client IP from X-Forwarded-For behind Render/ALB proxies."""
    proxy_limiter = Limiter(key_func=get_client_ip)
    proxy_app = create_app(limiter_instance=proxy_limiter)

    with TestClient(proxy_app) as proxy_client:
        client_a_headers = {"X-Forwarded-For": "203.0.113.10, 10.0.0.1"}
        client_b_headers = {"X-Forwarded-For": "198.51.100.25, 10.0.0.1"}

        for idx in range(30):
            resp = proxy_client.post(
                "/api/predict",
                json={"headline": f"NASA launches orbital telescope mission {idx}"},
                headers=client_a_headers,
            )
            assert resp.status_code == 200

        blocked_a = proxy_client.post(
            "/api/predict",
            json={"headline": "NASA launches orbital telescope mission overflow"},
            headers=client_a_headers,
        )
        assert blocked_a.status_code == 429
        assert int(blocked_a.headers["Retry-After"]) >= 1

        # Distinct client IP behind the same reverse proxy remains unthrottled.
        allowed_b = proxy_client.post(
            "/api/predict",
            json={"headline": "Manchester United wins Premier League derby match"},
            headers=client_b_headers,
        )
        assert allowed_b.status_code == 200
        assert allowed_b.json()["predicted_category"] == "Sports"


def test_health_exposes_git_commit_and_default_rate_limit_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/health reflects RENDER_GIT_COMMIT/GIT_COMMIT and default limiter emits headers."""
    monkeypatch.setenv("GIT_COMMIT", "abc1234")
    monkeypatch.setenv("RENDER_GIT_COMMIT", "render9999")
    with TestClient(app) as test_client:
        health_resp = test_client.get("/api/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["git_commit"] == "render9999"

        monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
        fallback_resp = test_client.get("/api/health")
        assert fallback_resp.status_code == 200
        assert fallback_resp.json()["git_commit"] == "abc1234"

        pred_resp = test_client.post(
            "/api/predict",
            json={"headline": "Federal Reserve holds benchmark interest rates steady"},
        )
        assert pred_resp.status_code == 200
        assert pred_resp.headers.get("X-RateLimit-Limit") == "30"
        assert pred_resp.headers.get("X-RateLimit-Remaining") == "29"
        assert "X-RateLimit-Reset" in pred_resp.headers


def test_origin_verify_token_and_security_headers() -> None:
    """ORIGIN_VERIFY_TOKEN blocks direct bypass requests and attaches security headers."""
    guarded_app = create_app(
        limiter_instance=Limiter(key_func=get_remote_address),
        origin_verify_token="cloudfront-secret-token-123",
    )
    with TestClient(guarded_app) as guarded_client:
        denied = guarded_client.get("/api/health")
        assert denied.status_code == 403

        wrong = guarded_client.post(
            "/api/predict",
            json={"headline": "NASA launches Mars orbiter"},
            headers={"x-origin-verify": "wrong-token"},
        )
        assert wrong.status_code == 403

        allowed = guarded_client.get(
            "/api/health",
            headers={"x-origin-verify": "cloudfront-secret-token-123"},
        )
        assert allowed.status_code == 200
        assert allowed.headers.get("X-Content-Type-Options") == "nosniff"
        assert allowed.headers.get("X-Frame-Options") == "DENY"
        assert allowed.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"


def test_lambda_handler_function_url_v2_roundtrip() -> None:
    """Mangum Lambda handler serves Function URL payload format 2.0 events cleanly."""
    from app.lambda_handler import handler

    health_event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/api/health",
        "rawQueryString": "",
        "headers": {"host": "example.lambda-url.ap-southeast-2.on.aws"},
        "requestContext": {
            "accountId": "anonymous",
            "apiId": "example",
            "domainName": "example.lambda-url.ap-southeast-2.on.aws",
            "domainPrefix": "example",
            "http": {
                "method": "GET",
                "path": "/api/health",
                "protocol": "HTTP/1.1",
                "sourceIp": "203.0.113.9",
                "userAgent": "pytest",
            },
            "requestId": "req-health-1",
            "routeKey": "$default",
            "stage": "$default",
            "time": "08/Dec/2026:03:00:00 +0000",
            "timeEpoch": 1796698800000,
        },
        "isBase64Encoded": False,
    }
    health_resp = handler(health_event, None)
    assert health_resp["statusCode"] == 200
    health_body = json.loads(health_resp["body"])
    assert health_body["model_loaded"] is True

    predict_event = {
        **health_event,
        "rawPath": "/api/predict",
        "headers": {
            "host": "example.lambda-url.ap-southeast-2.on.aws",
            "content-type": "application/json",
            "x-forwarded-for": "203.0.113.10",
        },
        "requestContext": {
            **health_event["requestContext"],
            "http": {
                **health_event["requestContext"]["http"],
                "method": "POST",
                "path": "/api/predict",
            },
            "requestId": "req-predict-1",
        },
        "body": json.dumps({"headline": "NASA launches Mars rover with quantum sensor"}),
    }
    predict_resp = handler(predict_event, None)
    assert predict_resp["statusCode"] == 200
    assert json.loads(predict_resp["body"])["predicted_category"] == "Sci/Tech"
