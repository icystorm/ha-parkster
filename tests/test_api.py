"""Tests for the API client."""

from unittest.mock import MagicMock

import aiohttp
import pytest

from custom_components.parkster.api import ParksterAuthError, ParksterClient, ParksterError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import LOGIN_URL, load


async def test_login_sends_device_params(hass, aioclient_mock):
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    client = ParksterClient(async_get_clientsession(hass), "a@b.se", "pw", "626")

    account = await client.login()

    assert account["id"] == 12345
    _, url, _, headers = aioclient_mock.mock_calls[0]
    assert url.query["platform"] == "android"
    assert url.query["version"] == "626"
    assert url.query["clientTime"].isdigit()
    assert headers["Accept"] == "application/json"


async def test_login_uses_basic_auth():
    """Basic auth with email and password goes on every request."""
    captured = {}

    class FakeResponse:
        status = 200

        async def json(self, content_type=None):
            return {"id": 1}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    session = MagicMock()

    def request(method, url, **kwargs):
        captured.update(kwargs, method=method, url=url)
        return FakeResponse()

    session.request = request
    await ParksterClient(session, "a@b.se", "pw").login()

    # base64("a@b.se:pw")
    assert captured["headers"]["Authorization"] == "Basic YUBiLnNlOnB3"
    assert captured["method"] == "GET"
    assert captured["data"] is None


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_error(hass, aioclient_mock, status):
    aioclient_mock.get(LOGIN_URL, status=status)
    client = ParksterClient(async_get_clientsession(hass), "a@b.se", "bad")
    with pytest.raises(ParksterAuthError):
        await client.login()


async def test_error_uses_display_message(hass, aioclient_mock):
    aioclient_mock.get(
        LOGIN_URL,
        status=400,
        json={"errorCode": 26, "data": {"displayMessage": "Already parked"}},
    )
    client = ParksterClient(async_get_clientsession(hass), "a@b.se", "pw")
    with pytest.raises(ParksterError, match="Already parked"):
        await client.login()


async def test_connection_error(hass, aioclient_mock):
    aioclient_mock.get(LOGIN_URL, exc=aiohttp.ClientError("boom"))
    client = ParksterClient(async_get_clientsession(hass), "a@b.se", "pw")
    with pytest.raises(ParksterError, match="Cannot reach"):
        await client.login()
