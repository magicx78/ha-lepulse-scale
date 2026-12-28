"""Setup, sensors, restore and diagnostics."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest

from custom_components.lepulse_scale import protocol
from custom_components.lepulse_scale.diagnostics import async_get_config_entry_diagnostics

from .common import MockConfigEntry
from .conftest import ADDRESS

pytestmark = pytest.mark.usefixtures("skip_bluetooth", "no_ble_start")


def _entity(hass: HomeAssistant, entry: MockConfigEntry, unique_suffix: str) -> str:
    registry = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(registry, entry.entry_id):
        if ent.unique_id.endswith(unique_suffix):
            return ent.entity_id
    raise AssertionError(unique_suffix)


async def test_setup_creates_devices_and_sensors(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.state is ConfigEntryState.LOADED

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), mock_entry.entry_id)
    assert len(devices) == 3  # scale + two persons
    entities = er.async_entries_for_config_entry(er.async_get(hass), mock_entry.entry_id)
    assert len(entities) == 2 + 2 * 11
    person_entities = [e for e in entities if e.config_subentry_id]
    assert len(person_entities) == 22

    coordinator = mock_entry.runtime_data
    alex = next(p for p in coordinator.profiles if p.name == "Alex")
    coordinator.async_handle_reading(protocol.Reading(1, 0, 90800, 72, 480), now=1_780_000_000.0)
    await hass.async_block_till_done()

    weight = hass.states.get(_entity(hass, mock_entry, f"{alex.person_id}_weight"))
    assert float(weight.state) == 90.8
    imp = hass.states.get(_entity(hass, mock_entry, f"{alex.person_id}_impedance"))
    assert imp.state == "480"
    fat = hass.states.get(_entity(hass, mock_entry, f"{alex.person_id}_body_fat"))
    assert 5 < float(fat.state) < 50
    assert fat.attributes["body_measured_at"].startswith("2026-05-28")

    # Next weigh-in without impedance: weight updates, body fat is kept
    coordinator.async_handle_reading(protocol.Reading(2, 0, 91300, None, None), now=1_780_003_600.0)
    await hass.async_block_till_done()
    weight = hass.states.get(_entity(hass, mock_entry, f"{alex.person_id}_weight"))
    assert float(weight.state) == 91.3
    kept = hass.states.get(_entity(hass, mock_entry, f"{alex.person_id}_body_fat"))
    assert kept.state == fat.state
    imp = hass.states.get(_entity(hass, mock_entry, f"{alex.person_id}_impedance"))
    assert imp.state == "unknown"

    ts = hass.states.get(_entity(hass, mock_entry, f"{alex.person_id}_last_measurement"))
    assert ts.state.startswith("2026-05-28")

    diag = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert diag["entry"]["data"]["address"] == "**REDACTED**"
    assert diag["persons"][0]["data"]["name"] == "**REDACTED**"
    stored = diag["measurements"][alex.person_id]
    assert stored["weight_kg"] == "**REDACTED**"
    assert stored["body"] == "**REDACTED**"
    assert "91.3" not in str(diag)
    assert diag["last_source"] is None
    assert diag["last_scanner"] is None

    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    assert mock_entry.state is ConfigEntryState.NOT_LOADED


async def test_unassigned_sensor(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    mock_entry.runtime_data.async_handle_reading(
        protocol.Reading(1, 0, 125000, None, None), now=1_780_000_000.0
    )
    await hass.async_block_till_done()
    state = hass.states.get(_entity(hass, mock_entry, "_unassigned_weight"))
    assert float(state.state) == 125.0
    assert state.attributes["impedance"] is None
    live = hass.states.get(_entity(hass, mock_entry, "_live_weight"))
    assert live.state == "unknown"


async def test_diagnostics_show_scanner(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    mock_entry.runtime_data.last_source = "proxy-1"
    scanner = type("Scanner", (), {"name": "Display board (proxy-1)"})()
    with patch(
        "custom_components.lepulse_scale.diagnostics.bluetooth.async_scanner_by_source",
        return_value=scanner,
    ):
        diag = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert diag["last_source"] == "proxy-1"
    assert diag["last_scanner"] == "Display board (proxy-1)"


async def test_reload_right_after_a_weigh_in_keeps_it_and_removal_deletes_it(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    mock_entry.runtime_data.async_handle_reading(
        protocol.Reading(1, 0, 90800, 72, 480), now=1_780_000_000.0
    )
    # The write is delayed by a second; the reload comes first
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert [m.weight_kg for m in mock_entry.runtime_data.data.measurements.values()] == [90.8]

    key = f"lepulse_scale.measurements.{mock_entry.entry_id}"
    assert key in hass_storage
    await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


async def test_diagnostics_hide_the_address_in_errors(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    mock_entry.runtime_data.data.last_session = {"error": f"connect failed: F4 - {ADDRESS}: x"}
    diag = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert diag["last_session"]["error"] == "connect failed: F4 - **REDACTED**: x"
    assert ADDRESS not in str(diag)
    assert diag["persons"][0]["data"]["sex"] == "**REDACTED**"
