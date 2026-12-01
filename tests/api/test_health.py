from collections.abc import AsyncIterator, Iterator

import pytest
from httpx import ASGITransport, AsyncClient

from application.api.app import create_app
from application.api.health import clear_readiness_checks, register_readiness_check


@pytest.fixture(autouse=True)
def _isolated_readiness_checks() -> Iterator[None]:
    clear_readiness_checks()
    yield
    clear_readiness_checks()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()
    transport = ASGITransport(app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


async def test_healthz_is_alive(client: AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_healthz_stays_alive_when_readiness_fails(client: AsyncClient) -> None:
    register_readiness_check("dependency", lambda: False)

    response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readyz_is_ok_when_no_checks_are_registered(client: AsyncClient) -> None:
    response = await client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {}}


async def test_readyz_is_ok_when_every_check_passes(client: AsyncClient) -> None:
    register_readiness_check("database", lambda: True)

    response = await client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": True}}


async def test_readyz_is_unavailable_when_any_check_fails(client: AsyncClient) -> None:
    register_readiness_check("database", lambda: True)
    register_readiness_check("cache", lambda: False)

    response = await client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "checks": {"database": True, "cache": False},
    }
