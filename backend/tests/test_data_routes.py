from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import data_routes
from app.auth import get_current_user
from app.main import create_app


class _BrokenBeginContext:
    async def __aenter__(self) -> None:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    async def __aexit__(self, *exc_info: object) -> bool:
        return False


class _BrokenEngine:
    def begin(self) -> _BrokenBeginContext:
        return _BrokenBeginContext()


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # These endpoints are gated at router-inclusion (main.py: `dependencies=[Depends(get_current_user)]`),
    # not injected into the handlers themselves, so any non-raising override satisfies it.
    monkeypatch.setattr(data_routes, "get_engine", lambda: _BrokenEngine())
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: {"id": 1, "email": "reader@example.com"}
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


BBOX = "34.0,32.0,35.0,33.0"


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", f"/api/canonical-network/corridors?bbox={BBOX}"),
        ("GET", "/api/canonical-network/corridors/some-corridor-id"),
        ("GET", f"/api/accident-attribution/accidents?bbox={BBOX}"),
        ("GET", "/api/accident-attribution/accidents/some-accident-id"),
        ("GET", "/api/accident-attribution/summary"),
    ],
)
def test_a_genuine_db_error_returns_503_with_retry_after_instead_of_a_500(
    client: TestClient, method: str, url: str
) -> None:
    response = client.request(method, url)

    assert response.status_code == 503, response.text
    assert response.headers["Retry-After"] == "5"
    assert "temporarily unavailable" in response.json()["detail"]
