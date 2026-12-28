"""Coordinator tests: assignment, history handling, persistence."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import json
import logging
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from bleak.backends.device import BLEDevice
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
import pytest

from custom_components.lepulse_scale import protocol
from custom_components.lepulse_scale.api import ScaleConnectionError, SessionResult
from custom_components.lepulse_scale.const import (
    CONNECT_ATTEMPTS,
    CONNECT_ATTEMPTS_MAX,
    CONNECT_ATTEMPTS_PER_EXTRA_PATH,
    CONNECT_BUDGET,
)
from custom_components.lepulse_scale.coordinator import LepulseScaleCoordinator
from custom_components.lepulse_scale.diagnostics import async_get_config_entry_diagnostics

from .common import MockConfigEntry
from .conftest import ADDRESS, make_service_info, person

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


def test_connect_attempt_constants() -> None:
    assert CONNECT_ATTEMPTS == 4  # one path: bleak-retry-connector default
    assert CONNECT_ATTEMPTS_PER_EXTRA_PATH == 2
    assert CONNECT_ATTEMPTS_MAX == 8
    assert CONNECT_BUDGET == 180.0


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


class FakeScanner:
    """Stands in for a habluetooth scanner; the optional methods can be left out."""

    def __init__(
        self,
        source: str,
        name: str,
        *,
        failures: int = 0,
        slots: int = 3,
        free: int = 3,
        allocated: list[str] | None = None,
        optional_methods: bool = True,
    ) -> None:
        self.source = source
        self.name = name
        self.failures = failures
        self.slots = slots
        self.free = free
        self.allocated = allocated or []
        if optional_methods:
            self.connection_failures = lambda _address: self.failures
            self.get_allocations = lambda: SimpleNamespace(
                adapter=source, slots=self.slots, free=self.free, allocated=self.allocated
            )


def scanner_device(scanner: FakeScanner, rssi: int) -> SimpleNamespace:
    return SimpleNamespace(
        scanner=scanner,
        ble_device=BLEDevice(ADDRESS, "F4", None),
        advertisement=SimpleNamespace(rssi=rssi),
    )


def one_path() -> list[SimpleNamespace]:
    return [scanner_device(FakeScanner("local", "hci0"), -60)]


def two_paths() -> tuple[FakeScanner, FakeScanner, list[SimpleNamespace]]:
    near = FakeScanner("aa:01", "ks-samsung")
    far = FakeScanner("aa:02", "waveshare")
    return near, far, [scanner_device(near, -67), scanner_device(far, -85)]


async def _run_session(
    coordinator: LepulseScaleCoordinator,
    outcome: object,
    *,
    devices: list[SimpleNamespace] | None = None,
    script: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> None:
    coordinator.policy.note_advertisement(time.monotonic())  # sessions start while it advertises

    async def run(_ble_device: BLEDevice, **kwargs: Any) -> object:
        if script is not None:
            await script(kwargs)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    coordinator.client.async_run_session = AsyncMock(side_effect=run)
    with (
        patch(
            "custom_components.lepulse_scale.coordinator.bluetooth.async_ble_device_from_address",
            return_value=BLEDevice(ADDRESS, "F4", None),
        ),
        patch(
            "custom_components.lepulse_scale.coordinator.bluetooth.async_scanner_devices_by_address",
            return_value=one_path() if devices is None else devices,
        ),
    ):
        await coordinator._async_session()


def attempts_used(coordinator: LepulseScaleCoordinator) -> int:
    return coordinator.client.async_run_session.call_args.kwargs["max_attempts"]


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


async def test_one_path_keeps_four_attempts(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    await _run_session(coordinator, SessionResult())
    assert attempts_used(coordinator) == 4
    assert coordinator.data.last_session["attempts_allowed"] == 4


async def test_two_paths_give_six_attempts(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    _, _, devices = two_paths()
    await _run_session(coordinator, SessionResult(), devices=devices)
    assert attempts_used(coordinator) == 6
    assert coordinator.data.last_session["attempts_allowed"] == 6


async def test_path_with_full_slots_is_excluded(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    near, far, devices = two_paths()
    far.free = 0  # all slots of the second proxy are taken
    await _run_session(coordinator, SessionResult(), devices=devices)
    assert attempts_used(coordinator) == 4
    sources = [p["source"] for p in coordinator.data.last_session["paths"]]
    assert sources == [near.source]


async def test_proxy_without_slot_info_still_counts(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    _, far, devices = two_paths()
    far.slots = 0  # slots == 0 means "unknown", not "full"
    far.free = 0
    await _run_session(coordinator, SessionResult(), devices=devices)
    assert attempts_used(coordinator) == 6


async def test_no_device_or_ble_device_does_not_connect(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    await _run_session(coordinator, SessionResult(), devices=[])
    coordinator.client.async_run_session.assert_not_called()
    assert coordinator.data.last_session["error"] == "no_connectable_path"
    assert not coordinator.policy.in_progress


async def test_all_slots_full_still_connects_with_base_attempts(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.lepulse_scale.coordinator")
    coordinator = await make(hass, mock_entry)
    near, far, devices = two_paths()
    near.free = far.free = 0  # a slot may free up while we retry
    await _run_session(coordinator, SessionResult(), devices=devices)
    assert attempts_used(coordinator) == 4
    assert coordinator.data.last_session["error"] is None
    assert [p["source"] for p in coordinator.data.last_session["paths"]] == ["aa:01", "aa:02"]
    debug = [r.getMessage() for r in ours(caplog) if r.levelno == logging.DEBUG]
    assert any("full slots" in m for m in debug)


async def test_last_session_records_paths_failures_and_route(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    near, far, devices = two_paths()

    async def script(kwargs: dict[str, Any]) -> None:
        near.failures += 2  # best proxy failed twice, then the other one connected
        far.allocated.append(ADDRESS)
        kwargs["on_connected"]()

    await _run_session(coordinator, SessionResult(), devices=devices, script=script)
    last = coordinator.data.last_session
    assert [p["source"] for p in last["paths"]] == ["aa:01", "aa:02"]
    assert last["paths"][0] == {
        "source": "aa:01",
        "name": "ks-samsung",
        "rssi": -67,
        "failures": 0,
        "slots": 3,
        "free": 3,
    }
    assert last["failed_paths"] == [{"source": "aa:01", "name": "ks-samsung", "failed": 2}]
    assert last["connected_via"] == {"source": "aa:02", "name": "waveshare"}
    assert last["attempts_allowed"] == 6


async def test_info_when_not_connected_via_best_path(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.lepulse_scale.coordinator")
    coordinator = await make(hass, mock_entry)
    near, far, devices = two_paths()

    async def via(scanner: FakeScanner, kwargs: dict[str, Any]) -> None:
        scanner.allocated.append(ADDRESS)
        kwargs["on_connected"]()

    await _run_session(coordinator, SessionResult(), devices=devices, script=lambda k: via(near, k))
    assert not [r for r in ours(caplog) if r.levelno == logging.INFO]
    debug = [r.getMessage() for r in ours(caplog) if r.levelno == logging.DEBUG]
    assert any("ks-samsung" in m and "6 attempts" in m for m in debug)

    near.allocated.clear()
    await _run_session(coordinator, SessionResult(), devices=devices, script=lambda k: via(far, k))
    infos = [r.getMessage() for r in ours(caplog) if r.levelno == logging.INFO]
    assert len(infos) == 1
    assert "waveshare" in infos[0]
    assert "ks-samsung" in infos[0]


async def test_info_only_when_route_changes(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.lepulse_scale.coordinator")
    coordinator = await make(hass, mock_entry)
    near, far, devices = two_paths()

    async def via(scanner: FakeScanner, kwargs: dict[str, Any]) -> None:
        near.allocated.clear()
        far.allocated.clear()
        scanner.allocated.append(ADDRESS)
        kwargs["on_connected"]()

    def infos() -> list[str]:
        return [r.getMessage() for r in ours(caplog) if r.levelno == logging.INFO]

    for _ in range(2):  # same non-strongest route twice: one line
        await _run_session(
            coordinator, SessionResult(), devices=devices, script=lambda k: via(far, k)
        )
    assert len(infos()) == 1

    await _run_session(coordinator, SessionResult(), devices=devices, script=lambda k: via(near, k))
    await _run_session(coordinator, SessionResult(), devices=devices, script=lambda k: via(far, k))
    assert len(infos()) == 2  # back on the non-strongest route after a change


async def test_warning_names_both_proxies(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.lepulse_scale.coordinator")
    coordinator = await make(hass, mock_entry)
    near, far, devices = two_paths()

    async def fail_everywhere(_kwargs: dict[str, Any]) -> None:
        near.failures += 3
        far.failures += 1

    for _ in range(3):
        await _run_session(
            coordinator,
            ScaleConnectionError("connect failed: boom"),
            devices=devices,
            script=fail_everywhere,
        )
    warnings = [r.getMessage() for r in ours(caplog) if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "paths: ks-samsung (-67 dBm, +3 failed), waveshare (-85 dBm, +1 failed)" in warnings[0]
    assert "last heard via" not in warnings[0]
    assert coordinator.data.last_session["error"] == "connect failed: boom"


async def test_scanner_without_optional_methods_does_not_break_session(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    bare = FakeScanner("old", "old-scanner", optional_methods=False)
    devices = [scanner_device(bare, -70), scanner_device(FakeScanner("x", "x"), -80)]

    async def script(kwargs: dict[str, Any]) -> None:
        kwargs["on_connected"]()

    await _run_session(coordinator, SessionResult(), devices=devices, script=script)
    last = coordinator.data.last_session
    assert last["error"] is None
    assert last["paths"][0] == {
        "source": "old",
        "name": "old-scanner",
        "rssi": -70,
        "failures": None,
        "slots": None,
        "free": None,
    }
    assert last["failed_paths"] == []
    assert last["connected_via"] is None
    assert attempts_used(coordinator) == 6


async def test_scanner_methods_returning_garbage_do_not_break_session(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    scanner = FakeScanner("odd", "odd")
    scanner.get_allocations = lambda: None
    scanner.connection_failures = lambda _address: 1 / 0
    await _run_session(
        coordinator, ScaleConnectionError("x"), devices=[scanner_device(scanner, -50)]
    )
    last = coordinator.data.last_session
    assert last["paths"][0]["failures"] is None
    assert last["paths"][0]["slots"] is None
    assert last["failed_paths"] == []


async def test_session_cancelled_while_connecting_ends_cleanly(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    started = asyncio.Event()

    async def hang(_kwargs: dict[str, Any]) -> None:
        started.set()
        await asyncio.sleep(CONNECT_BUDGET)

    coordinator.policy.session_started(0.0)
    task = asyncio.create_task(_run_session(coordinator, SessionResult(), script=hang))
    await started.wait()
    assert not coordinator.data.connected  # only connecting so far
    assert coordinator.policy.in_progress  # guards against a parallel second session

    task.cancel()  # what unloading the entry does to its background tasks
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not coordinator.policy.in_progress
    assert not coordinator.data.connected


async def test_diagnostics_with_paths_are_json_serializable(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    hass.config.components.update({"bluetooth", "bluetooth_adapters"})
    mock_entry.add_to_hass(hass)
    with patch(
        "custom_components.lepulse_scale.coordinator.LepulseScaleCoordinator.async_start",
        return_value=lambda: None,
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
    coordinator = mock_entry.runtime_data
    near, far, devices = two_paths()

    async def script(kwargs: dict[str, Any]) -> None:
        near.failures += 2
        far.allocated.append(ADDRESS)
        kwargs["on_connected"]()

    await _run_session(coordinator, SessionResult(), devices=devices, script=script)
    diag = await async_get_config_entry_diagnostics(hass, mock_entry)
    dumped = json.loads(json.dumps(diag))
    assert dumped["policy"]["skipped_sessions"] == 0
    assert dumped["policy"]["last_seen"] is not None
    last = dumped["last_session"]
    assert len(last["paths"]) == 2
    assert last["failed_paths"][0]["failed"] == 2
    assert last["connected_via"]["name"] == "waveshare"


class Burst:
    """Drives the presence poll with a fake clock and identical packets (no callbacks)."""

    def __init__(self, coordinator: LepulseScaleCoordinator, entry: MockConfigEntry) -> None:
        self.coordinator = coordinator
        self.now = 0.0
        self.packet_time: float | None = None
        self.started: list[float] = []
        self.entry = entry

    def _info(self) -> SimpleNamespace | None:
        if self.packet_time is None:
            return None
        return SimpleNamespace(time=self.packet_time, rssi=-61, source="proxy-1")

    def _start(self, _hass: HomeAssistant, coro: Any, _name: str) -> None:
        coro.close()
        self.started.append(self.now)

    def tick(self, now: float, packet_time: float | None = None) -> None:
        self.now = now
        if packet_time is not None:
            self.packet_time = packet_time
        with (
            patch(
                "custom_components.lepulse_scale.coordinator.time",
                SimpleNamespace(monotonic=lambda: self.now, time=time.time),
            ),
            patch(
                "custom_components.lepulse_scale.coordinator.bluetooth.async_last_service_info",
                return_value=self._info(),
            ),
            patch(
                "custom_components.lepulse_scale.coordinator.bluetooth.async_address_present",
                return_value=True,
            ),
            patch.object(self.entry, "async_create_background_task", self._start),
        ):
            self.coordinator._async_tick(None)  # type: ignore[arg-type]


async def test_poll_starts_session_within_one_tick_of_a_burst(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    burst = Burst(coordinator, mock_entry)
    coordinator.policy.interval = 600
    coordinator.policy.session_started(0.0)
    coordinator.policy.session_finished(1.0, saw_weight=False, got_result=False)
    coordinator.policy.interval = 600
    for now in range(2, 100, 2):  # silent: nothing starts, however long it takes
        burst.tick(float(now))
    assert burst.started == []
    burst.tick(100.0, packet_time=99.5)  # same packet content as always, only the time moves
    assert burst.started == [100.0]
    assert coordinator.policy.interval == 30  # the wake-up reset the long interval
    assert coordinator.last_rssi == -61
    assert coordinator.last_source == "proxy-1"


async def test_replay_of_two_measured_bursts(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    burst = Burst(coordinator, mock_entry)
    packets = [float(t) for t in (*range(0, 14, 2), *range(105, 119, 2))]
    for now in range(0, 130, 2):
        heard = [p for p in packets if p <= now]
        burst.tick(float(now), packet_time=heard[-1] if heard else None)
        if coordinator.policy.in_progress and now >= burst.started[-1] + 4:
            # a failed session; the interval backs off but a wake-up resets it
            coordinator.policy.session_finished(float(now), saw_weight=False, got_result=False)
    assert len(burst.started) == 2
    assert burst.started[0] - 0 <= 3
    assert burst.started[1] - 105 <= 3


async def test_connect_phase_outlasts_the_burst(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    burst = Burst(coordinator, mock_entry)
    burst.tick(0.0, packet_time=0.0)
    assert burst.started == [0.0]
    for now in range(2, 61, 2):  # a 28 s connect is normal; the scale is silent meanwhile
        burst.tick(float(now))
    assert burst.started == [0.0]  # nothing aborted, no second session
    assert coordinator.policy.in_progress


async def test_callback_and_tick_count_the_same_packet_once(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    burst = Burst(coordinator, mock_entry)
    info = make_service_info()
    info.time = 100.0
    burst.now = 100.0
    with (
        patch(
            "custom_components.lepulse_scale.coordinator.time",
            SimpleNamespace(monotonic=lambda: 100.0, time=time.time),
        ),
        patch.object(mock_entry, "async_create_background_task", burst._start),
    ):
        coordinator._async_on_advertisement(info, bluetooth.BluetoothChange.ADVERTISEMENT)
    assert burst.started == [100.0]
    coordinator.policy.session_finished(104.0, saw_weight=False, got_result=False)
    burst.tick(106.0, packet_time=100.0)  # the poll sees the very same packet
    assert burst.started == [100.0]  # not a second wake-up, no second session
    assert coordinator.policy.last_advertisement == 104.0


async def test_failure_while_advertising_still_counts(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    await _run_session(coordinator, ScaleConnectionError("connect failed: x"))
    assert coordinator._failed_sessions == 1
    assert coordinator.policy.interval == 60


async def test_no_connectable_path_does_not_back_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.lepulse_scale.coordinator")
    coordinator = await make(hass, mock_entry)
    await _run_session(coordinator, SessionResult(), devices=[])
    assert coordinator.policy.interval == 30
    assert coordinator.policy.skipped_sessions == 1
    assert any("skipping" in r.getMessage() for r in ours(caplog))


async def test_fast_connect_failure_is_retried_inside_the_burst(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.lepulse_scale.coordinator")
    coordinator = await make(hass, mock_entry)
    burst = Burst(coordinator, mock_entry)
    failures = 0
    for now in range(0, 40, 2):
        burst.tick(float(now), packet_time=float(now) if now <= 13 else None)
        if coordinator.policy.in_progress:  # connects fail within a second
            coordinator.policy.session_finished(
                float(now) + 0.4, saw_weight=False, got_result=False, connect_failed=True
            )
            failures += 1
    # one wake-up session, then three retries spaced by the tick, then nothing
    assert len(burst.started) == 4
    assert burst.started[1] - burst.started[0] <= 4
    assert burst.started[3] <= 13
    assert coordinator.policy.retries_done == 3
    retry_lines = [r.getMessage() for r in ours(caplog) if "inside the burst" in r.getMessage()]
    assert retry_lines == [
        "Retrying inside the burst (1/3)",
        "Retrying inside the burst (2/3)",
        "Retrying inside the burst (3/3)",
    ]


async def test_connect_failure_marks_policy_but_failure_after_connect_does_not(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    await _run_session(coordinator, ScaleConnectionError("connect failed: x"))
    assert coordinator.policy._retry_open

    async def connect(kwargs: dict[str, Any]) -> None:
        kwargs["on_connected"]()

    await _run_session(coordinator, ScaleConnectionError("session failed: y"), script=connect)
    assert not coordinator.policy._retry_open
    await _run_session(coordinator, SessionResult(), devices=[])  # no_connectable_path
    assert not coordinator.policy._retry_open


async def test_future_scale_clock_is_limited_to_now(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    m = coordinator.async_handle_reading(reading(90.0, history=True, ts=int(NOW) + 3600), now=NOW)
    assert m.timestamp == NOW


async def test_current_user_is_first_and_never_cut_off(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain="lepulse_scale",
        data={"address": ADDRESS},
        subentries_data=[
            person(name, height, 1980, "male", weight)
            for name, height, weight in (
                ("A", 181, 95.0),
                ("B", 182, 80.0),
                ("C", 183, 65.0),
                ("D", 184, 50.0),
            )
        ],
    )
    coordinator = await make(hass, entry)
    coordinator.async_handle_reading(reading(50.5), now=NOW)
    data = coordinator._user_data()
    assert data.current.height_cm == 184
    assert [u.height_cm for u in data.all_users] == [184, 181, 182, 183]


async def test_changed_profile_weight_is_the_new_reference(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    alex = ids(coordinator)["Alex"]
    coordinator.async_handle_reading(reading(90.0), now=NOW)
    # After a long break the weight is outside the tolerance
    assert coordinator.async_handle_reading(reading(75.0), now=NOW + 1).person_id is None
    await coordinator.async_save()

    sub = mock_entry.subentries[alex]
    hass.config_entries.async_update_subentry(
        mock_entry, sub, data={**sub.data, "initial_weight": 76.0}
    )
    for _ in range(2):  # the correction also survives a restart before the next weigh-in
        coordinator = LepulseScaleCoordinator(hass, mock_entry)
        await coordinator._async_setup()
        await coordinator.async_save()
    assert coordinator.data.measurements[alex].weight_kg == 90.0
    assert coordinator.async_handle_reading(reading(75.0), now=NOW + 2).person_id == alex
    # From here on the last weigh-in counts again
    assert coordinator.reference_kg(coordinator.profile(alex)) == 75.0
    await coordinator.async_save()


async def test_damaged_record_does_not_block_setup(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    coordinator = await make(hass, mock_entry)
    people = ids(coordinator)
    coordinator.async_handle_reading(reading(60.0), now=NOW)
    payload = coordinator._stored_payload()
    payload["measurements"][people["Alex"]] = {"timestamp": None}
    payload["unassigned"] = "broken"
    await coordinator._store.async_save(payload)
    restored = LepulseScaleCoordinator(hass, mock_entry)
    await restored._async_setup()
    assert list(restored.data.measurements) == [people["Sam"]]
    assert restored.data.unassigned is None
    assert "damaged stored measurement" in caplog.text


async def test_unexpected_error_is_recorded(
    hass: HomeAssistant, mock_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    coordinator = await make(hass, mock_entry)
    await _run_session(coordinator, RuntimeError("bug"))
    assert coordinator.data.last_session["error"] == "unexpected RuntimeError"
    assert not coordinator.policy.in_progress
    assert "Unexpected error in the session" in caplog.text


async def test_repeated_live_values_do_not_update_entities(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await make(hass, mock_entry)
    with patch.object(coordinator, "async_update_listeners") as update:
        for grams in (80_000, 80_000, 80_100):
            coordinator._on_live(protocol.LiveWeight(1, 1, grams))
    assert update.call_count == 2
