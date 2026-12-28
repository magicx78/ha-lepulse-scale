"""Config, options and subentry flow tests."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.lepulse_scale.const import (
    CONF_BIRTH_YEAR,
    CONF_HEIGHT,
    CONF_INITIAL_WEIGHT,
    CONF_SEND_USER_DATA,
    CONF_SEX,
    CONF_TOLERANCE,
    DOMAIN,
    SEX_FEMALE,
    SUBENTRY_TYPE_PERSON,
)

from .common import MockConfigEntry
from .conftest import ADDRESS, make_service_info

pytestmark = pytest.mark.usefixtures("skip_bluetooth")

SETUP = "custom_components.lepulse_scale.async_setup_entry"
DISCOVERED = "custom_components.lepulse_scale.config_flow.async_discovered_service_info"


async def test_bluetooth_discovery(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=make_service_info(),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ADDRESS: ADDRESS}
    assert result["options"][CONF_TOLERANCE] == 8.0
    assert result["result"].unique_id == ADDRESS


async def test_bluetooth_discovery_already_configured(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=make_service_info(),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_bluetooth_discovery_not_supported(hass: HomeAssistant) -> None:
    info = make_service_info(name="OTHER", uuids=[])
    info.manufacturer_data.clear()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=info
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_user_step(hass: HomeAssistant) -> None:
    # Passive scan: no service UUID, but name F4 + manufacturer id
    with patch(DISCOVERED, return_value=[make_service_info(uuids=[])]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: ADDRESS}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_step_no_devices(hass: HomeAssistant) -> None:
    with patch(DISCOVERED, return_value=[]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_options_flow(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TOLERANCE: 5.0, CONF_SEND_USER_DATA: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {CONF_TOLERANCE: 5.0, CONF_SEND_USER_DATA: False}


PERSON = {
    CONF_NAME: "Kim",
    CONF_HEIGHT: 172,
    CONF_BIRTH_YEAR: 1990,
    CONF_SEX: SEX_FEMALE,
    CONF_INITIAL_WEIGHT: 64.5,
}


async def test_add_person_subentry(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (mock_entry.entry_id, SUBENTRY_TYPE_PERSON),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    # Duplicate name is rejected
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**PERSON, CONF_NAME: "alex"}
    )
    assert result["errors"] == {CONF_NAME: "name_exists"}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], PERSON)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    persons = [s for s in mock_entry.subentries.values() if s.title == "Kim"]
    assert len(persons) == 1
    assert persons[0].data == PERSON


async def test_reconfigure_person(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    mock_entry.add_to_hass(hass)
    subentry = next(iter(mock_entry.subentries.values()))
    result = await mock_entry.start_subentry_reconfigure_flow(hass, subentry.subentry_id)
    assert result["step_id"] == "reconfigure"
    # The name of another person is rejected, keeping the own one is fine
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**PERSON, CONF_NAME: "sam"}
    )
    assert result["errors"] == {CONF_NAME: "name_exists"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**PERSON, CONF_NAME: "Alex", CONF_HEIGHT: 186}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_entry.subentries[subentry.subentry_id].data[CONF_HEIGHT] == 186
