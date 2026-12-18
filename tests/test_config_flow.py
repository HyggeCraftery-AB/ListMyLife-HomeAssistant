"""Connecting with the code from the app."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.listmylife.config_flow import clean_code
from custom_components.listmylife.const import API_BASE, CONF_TOKEN, DOMAIN

from .conftest import ACCOUNT_ID

REDEEM = f"{API_BASE}/v1/connect-codes/redeem"
ME = f"{API_BASE}/v1/me"


@pytest.fixture(autouse=True)
def no_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not start the integration after the flow."""

    async def ok(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.listmylife.async_setup_entry", ok)


def test_clean_code() -> None:
    assert clean_code("123 456") == "123456"
    assert clean_code("123-456") == "123456"
    assert clean_code("12345") is None
    assert clean_code("abcdef") is None


async def test_connect_with_code(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.post(REDEEM, json={"token": "new-key", "label": "Home Assistant"}, status=201)
    aioclient_mock.get(ME, json={"account_id": ACCOUNT_ID, "status": "free"})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123 456"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_TOKEN: "new-key"}
    assert result["result"].unique_id == ACCOUNT_ID
    # The code goes with the provider, so the app shows "Home Assistant".
    assert aioclient_mock.mock_calls[0][2] == {"code": "123456", "provider": "homeassistant"}


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (404, {"error": "not_found"}, {"code": "invalid_code"}),
        (429, {"error": "rate_limited"}, {"base": "too_many_tries"}),
        (402, {"error": "limit_reached", "limit": "api_keys"}, {"base": "connection_limit"}),
        (500, {"error": "internal"}, {"base": "cannot_connect"}),
    ],
)
async def test_errors_then_success(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, body: dict, error: dict
) -> None:
    aioclient_mock.post(REDEEM, json=body, status=status)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == error
    aioclient_mock.clear_requests()
    aioclient_mock.post(REDEEM, json={"token": "k"}, status=201)
    aioclient_mock.get(ME, json={"account_id": ACCOUNT_ID})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_wrong_format(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "12"})
    assert result["errors"] == {"code": "invalid_format"}


async def test_same_account_updates_key(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    aioclient_mock.post(REDEEM, json={"token": "fresh"}, status=201)
    aioclient_mock.get(ME, json={"account_id": ACCOUNT_ID})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data[CONF_TOKEN] == "fresh"


async def test_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    aioclient_mock.post(REDEEM, json={"token": "renewed"}, status=201)
    aioclient_mock.get(ME, json={"account_id": "someone-else"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
    assert result["reason"] == "wrong_account"
    result = await config_entry.start_reauth_flow(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.post(REDEEM, json={"token": "renewed"}, status=201)
    aioclient_mock.get(ME, json={"account_id": ACCOUNT_ID})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_TOKEN] == "renewed"


async def test_reconfigure(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    aioclient_mock.post(REDEEM, json={"token": "again"}, status=201)
    aioclient_mock.get(ME, json={"account_id": ACCOUNT_ID})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_TOKEN] == "again"
