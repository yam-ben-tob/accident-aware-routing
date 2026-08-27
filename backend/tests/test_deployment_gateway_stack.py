from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest


pytestmark = pytest.mark.integration

if os.getenv("RUN_GATEWAY_INTEGRATION") != "true":
    pytest.skip("requires the final Nginx Compose gateway", allow_module_level=True)


GATEWAY_URL = os.environ["GATEWAY_TEST_URL"]
API_URL = "http://api:8000"


def test_nginx_serves_the_compiled_application_and_proxies_api() -> None:
    page = httpx.get(f"{GATEWAY_URL}/", timeout=5)
    protected_api = httpx.get(f"{GATEWAY_URL}/api/auth/me", timeout=5)

    assert page.status_code == 200
    assert 'id="root"' in page.text
    assert "/assets/" in page.text
    assert protected_api.status_code == 401
    assert protected_api.json() == {"detail": "Authentication required."}


def test_gateway_keeps_test_routes_hidden_and_enforces_request_bound() -> None:
    hidden = httpx.post(f"{GATEWAY_URL}/api/testing/score-route-candidates", json={})
    oversized = httpx.post(
        f"{GATEWAY_URL}/api/auth/signup",
        content=b"x" * 17_000,
        headers={"content-type": "application/json"},
    )

    assert hidden.status_code == 404
    assert oversized.status_code == 413


def test_nginx_throttles_a_rapid_request_burst_before_it_reaches_the_backend() -> None:
    # frontend/nginx.conf's limit_req_zone allows 25r/s on /api/ with a burst of 50 served
    # immediately (nodelay) before excess requests are rejected outright with 429 - this must
    # hold in the real, compiled Nginx image, not just in the checked-in config file. Targeting
    # an undefined /api/ path (rather than a real endpoint) isolates nginx's own throttling from
    # any app-level Redis rate limiter: FastAPI's router can only ever answer 404 for a path with
    # no matching route, so any 429 in the response set must have come from nginx itself.
    #
    # Must be genuinely concurrent, not a sequential loop: limit_req is a time-based leaky
    # bucket, not a request counter, so a sequential loop's effective rate depends entirely on
    # how fast this machine happens to complete each round trip - fast enough locally to trip
    # the burst, but slow enough on a loaded CI runner that the bucket keeps draining between
    # requests and the limit is never actually exceeded (this genuinely happened: passed here,
    # then failed in CI with every response a plain 404). Firing many requests at once removes
    # that dependency on machine speed entirely.
    def fetch(_: int) -> int:
        return httpx.get(f"{GATEWAY_URL}/api/this-route-does-not-exist-anywhere", timeout=5).status_code

    with ThreadPoolExecutor(max_workers=60) as executor:
        statuses = list(executor.map(fetch, range(200)))

    assert 429 in statuses, f"expected at least one 429 among the burst, got {sorted(set(statuses))}"
    assert set(statuses) <= {404, 429}, f"unexpected status among the burst: {sorted(set(statuses))}"


def test_internal_readiness_reports_live_dependencies_and_worker_capacity() -> None:
    readiness = httpx.get(f"{API_URL}/health/ready", timeout=5)
    metrics = httpx.get(f"{API_URL}/health/metrics", timeout=5)

    assert readiness.status_code == 200
    checks = readiness.json()["checks"]
    assert set(checks) == {"database", "redis", "osrm", "data_compatibility", "queue_worker"}
    assert all(check["status"] == "ready" for check in checks.values())
    assert checks["queue_worker"]["workers"] >= 1
    assert checks["queue_worker"]["queue_capacity"] >= checks["queue_worker"]["queue_depth"]
    assert metrics.status_code == 200
    assert set(metrics.json()["metrics"]) == {
        "uptime_seconds", "upstream_failures", "queue_depth", "queue_capacity"
    }
