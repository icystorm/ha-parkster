"""Tests for the config flow."""

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.parkster.const import (
    CONF_APP_VERSION,
    CONF_SCAN_INTERVAL,
    DOMAIN,
)

from .conftest import LOGIN_URL, load

USER = {"username": "user@example.com", "password": "secret"}


async def test_user_flow_success(hass, aioclient_mock):
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "user@example.com"
    assert result["data"] == USER
    assert result["result"].unique_id == "12345"


async def test_user_flow_invalid_auth_then_recovers(hass, aioclient_mock):
    aioclient_mock.get(LOGIN_URL, status=401)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER)
    assert result["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_cannot_connect(hass, aioclient_mock):
    aioclient_mock.get(LOGIN_URL, status=500)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured(hass, aioclient_mock, config_entry):
    config_entry.add_to_hass(hass)
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(hass, aioclient_mock, config_entry):
    config_entry.add_to_hass(hass)
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": "new"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data["password"] == "new"
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(config_entry.entry_id)


async def test_reauth_wrong_account(hass, aioclient_mock, config_entry):
    config_entry.add_to_hass(hass)
    other = load("login_idle.json") | {"id": 999}
    aioclient_mock.get(LOGIN_URL, json=other)
    result = await config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": "new"}
    )
    assert result["reason"] == "wrong_account"
    assert config_entry.data["password"] == "secret"


async def test_options_flow(hass, aioclient_mock, config_entry):
    config_entry.add_to_hass(hass)
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_SCAN_INTERVAL: 30, "extend_minutes": 20, CONF_APP_VERSION: "800"},
    )
    await hass.async_block_till_done()

    assert config_entry.options == {
        "notify_enabled": True,
        CONF_SCAN_INTERVAL: 30,
        "extend_minutes": 20,
        CONF_APP_VERSION: "800",
        "autostop": "off",
        "near_distance": 200,
        "drive_distance": 300,
    }
    assert config_entry.runtime_data.update_interval.total_seconds() == 30 * 60
    _, url, _, _ = aioclient_mock.mock_calls[-1]
    assert url.query["version"] == "800"


async def test_phone_number_spaces_removed(hass, aioclient_mock):
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "070 123 45 67", "password": "pw"}
    )
    assert result["data"]["username"] == "0701234567"
    assert result["title"] == "0701234567"


async def test_options_list_mobile_app_phones(hass, aioclient_mock, config_entry):
    config_entry.add_to_hass(hass)
    aioclient_mock.get(LOGIN_URL, json=load("login_idle.json"))
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    hass.services.async_register("notify", "mobile_app_patricks_iphone", lambda c: None)
    hass.services.async_register("notify", "persistent_notification", lambda c: None)

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    selector = result["data_schema"].schema["notify_service"]
    options = selector.config["options"]
    assert options == [{"value": "mobile_app_patricks_iphone", "label": "Patricks Iphone"}]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "notify_enabled": True,
            "notify_service": "mobile_app_patricks_iphone",
            CONF_SCAN_INTERVAL: 15,
            "extend_minutes": 15,
            CONF_APP_VERSION: "725",
        },
    )
    await hass.async_block_till_done()
    assert config_entry.options["notify_service"] == "mobile_app_patricks_iphone"
