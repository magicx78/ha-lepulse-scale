"""Coordinator tests: assignment, history handling, persistence."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, patch

from bleak.backends.device import BLEDevice
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lepulse_scale import protocol
from custom_components.lepulse_scale.api import ScaleConnectionError, SessionResult
from custom_components.lepulse_scale.const import CONNECT_ATTEMPTS
from custom_components.lepulse_scale.coordinator import LepulseScaleCoordinator

from .conftest import ADDRESS, make_service_info

NOW = 1_780_000_000.0  # 2026-05-28


def reading(
    kg: float, *, impedance: int | None = None, history: bool = False, ts: int | None = None
) -> protocol.Reading:
    return protocol.Reading(
        seq=1,
        status=0,
        grams=round(kg * 1000),
        pulse=70 if impedance else None,
        impedance=impedance,
        timestamp=ts,
        history=history,
    )


async def make(hass: HomeAssistant, entry: MockConfigEntry) -> LepulseScaleCoordinator:
    entry.add_to_hass(hass)
    coordinator = LepulseScaleCoordinator(hass, entry)
    await coordinator._async_setup()
    return coordinator


def ids(coordinator: LepulseScaleCoordinator) -> dict[str, str]:
    return {p.name: p.person_id for p in coordinator.profiles}


async def test_household_assignment(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    coordinator = await make(hass, mock_entry)
    people = ids(coordinator)

    first = coordinator.async_handle_reading(reading(91.2, impedance=480), now=NOW)
    assert first is not None
    assert first.person_id == people["Alex"]
    assert first.bmi == 26.6
    assert first.body is not None
    assert first.body["body_fat_percent"] > 0

    second = coordinator.async_handle_reading(reading(59.4), now=NOW + 60)
    assert second.person_id == people["Sam"]
    assert second.body is None  # no impedance

    assert coordinator.data.measurements[people["Alex"]].weight_kg == 91.2
    assert coordinator.data.measurements[people["Sam"]].weight_kg == 59.4


async def test_drift_over_weeks(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    coordinator = await make(hass, mock_entry)
    people = ids(coordinator)
    weight = 90.0
    for week in range(16):
        weight += 0.6  # Alex gains ~10 kg over four months
        m = coordinator.async_handle_reading(reading(weight), now=NOW + week * 604_800)
        assert m.person_id == people["Alex"]
    sam = coordinator.async_handle_reading(reading(61.0), now=NOW + 20 * 604_800)
    assert sam.person_id == people["Sam"]


async def test_outlier_goes_to_unassigned(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    coordinator = await make(hass, mock_entry)
    m = coordinator.async_handle_reading(reading(120.0), now=NOW)
    assert m.person_id is None
    assert coordinator.data.unassigned is m
    assert m.body is None
    assert coordinator.data.measurements == {}


async def test_light_objects_are_ignored(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    coordinator = await make(hass, mock_entry)
    assert coordinator.async_handle_reading(reading(7.8), now=NOW) is None
    assert coordinator.data.unassigned is None
    assert coordinator.data.measurements == {}


async def test_history_only_if_newer(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    coordinator = await make(hass, mock_entry)
    people = ids(coordinator)
    coordinator.async_handle_reading(reading(90.5), now=NOW)

    old = coordinator.async_handle_reading(
        reading(89.0, history=True, ts=int(NOW) - 86_400), now=NOW + 10
    )
    assert old is None
    assert coordinator.data.measurements[people["Alex"]].weight_kg == 90.5

    newer = coordinator.async_handle_reading(
        reading(90.1, impedance=470, history=True, ts=int(NOW) + 5), now=NOW + 10
    )
    assert newer is not None
    assert newer.history
    assert newer.timestamp == NOW + 5


async def test_history_with_unset_clock_uses_now(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    m = coordinator.async_handle_reading(reading(60.2, history=True, ts=1000), now=NOW)
    assert m.timestamp == NOW


async def test_persistence(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    coordinator = await make(hass, mock_entry)
    coordinator.async_handle_reading(reading(91.0, impedance=480), now=NOW)
    coordinator.async_handle_reading(reading(130.0), now=NOW)
    await coordinator._store.async_save(coordinator._stored_payload())

    restored = LepulseScaleCoordinator(hass, mock_entry)
    await restored._async_setup()
    alex = ids(restored)["Alex"]
    assert restored.data.measurements[alex].weight_kg == 91.0
    assert restored.data.measurements[alex].body is not None
    assert restored.data.unassigned.weight_kg == 130.0


async def test_user_data(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    coordinator = await make(hass, mock_entry)
    data = coordinator._user_data()
    assert data is not None
    assert len(data.all_users) == 2
    assert data.all_users[0].weight_kg == 90.0  # profile start weight
    coordinator.async_handle_reading(reading(59.0), now=NOW)
    assert coordinator._user_data().current.height_cm == 165  # last weighed: Sam

    hass.config_entries.async_update_entry(mock_entry, options={"send_user_data": False})
    assert coordinator._user_data() is None


async def test_body_values_kept_without_impedance(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    alex = ids(coordinator)["Alex"]
    with_imp = coordinator.async_handle_reading(reading(90.0, impedance=480), now=NOW)
    assert with_imp.body_timestamp == NOW

    quick = coordinator.async_handle_reading(reading(91.0), now=NOW + 3600)
    assert quick.weight_kg == 91.0
    assert quick.bmi == 26.6  # recomputed from the new weight
    assert quick.impedance is None
    assert quick.body == with_imp.body  # carried over
    assert quick.body_timestamp == NOW

    again = coordinator.async_handle_reading(reading(90.5), now=NOW + 7200)
    assert again.body_timestamp == NOW

    fresh = coordinator.async_handle_reading(reading(90.2, impedance=470), now=NOW + 9000)
    assert fresh.body != with_imp.body
    assert fresh.body_timestamp == NOW + 9000
    assert coordinator.data.measurements[alex] is fresh

    # Persisted and restored with the carry-over timestamp
    coordinator.async_handle_reading(reading(90.4), now=NOW + 9900)
    await coordinator._store.async_save(coordinator._stored_payload())
    restored = LepulseScaleCoordinator(hass, mock_entry)
    await restored._async_setup()
    assert restored.data.measurements[alex].body_timestamp == NOW + 9000


async def test_no_body_values_ever_stays_empty(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    m = coordinator.async_handle_reading(reading(60.0), now=NOW)
    assert m.body is None
    assert m.body_timestamp is None


def test_connect_attempts_use_bleak_default() -> None:
    assert CONNECT_ATTEMPTS == 4


async def test_advertisement_records_source(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    assert coordinator.last_source is None
    info = make_service_info()
    info.source = "proxy-1"
    with patch.object(coordinator, "_async_maybe_connect"):
        coordinator._async_on_advertisement(info, bluetooth.BluetoothChange.ADVERTISEMENT)
    assert coordinator.last_source == "proxy-1"
    assert coordinator.last_rssi == -60


def ours(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "custom_components.lepulse_scale.coordinator"]


async def _run_session(coordinator: LepulseScaleCoordinator, outcome: object) -> None:
    run = AsyncMock(side_effect=[outcome] if isinstance(outcome, Exception) else None)
    if not isinstance(outcome, Exception):
        run.return_value = outcome
    coordinator.client.async_run_session = run
    with patch(
        "custom_components.lepulse_scale.coordinator.bluetooth.async_ble_device_from_address",
        return_value=BLEDevice(ADDRESS, "F4", None),
    ):
        await coordinator._async_session()


async def test_failure_logging_is_once_per_outage(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.lepulse_scale.coordinator")
    coordinator = await make(hass, mock_entry)
    fail = ScaleConnectionError("connect failed: boom")

    for _ in range(2):
        await _run_session(coordinator, fail)
    assert not [r for r in ours(caplog) if r.levelno >= logging.WARNING]

    for _ in range(4):
        await _run_session(coordinator, fail)
    warnings = [r for r in ours(caplog) if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "boom" in warnings[0].getMessage()

    await _run_session(coordinator, SessionResult())
    await _run_session(coordinator, SessionResult())
    infos = [r for r in ours(caplog) if r.levelno == logging.INFO]
    assert len(infos) == 1

    # A new outage warns again
    for _ in range(3):
        await _run_session(coordinator, fail)
    assert len([r for r in ours(caplog) if r.levelno == logging.WARNING]) == 2
