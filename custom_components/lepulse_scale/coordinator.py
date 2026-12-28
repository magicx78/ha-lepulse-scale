"""Push coordinator: decides when to connect and keeps the latest measurements."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
import logging
import time
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import body, protocol
from .api import LepulseScaleClient, ScaleConnectionError, SessionResult, UserData
from .connect_paths import (
    ConnectPath,
    best_path,
    build_paths,
    connected_path,
    describe,
    failed_paths,
)
from .connect_policy import ConnectPolicy, connect_attempts
from .const import (
    ADV_FRESH,
    BURST_RETRIES,
    BURST_RETRY_SPACING,
    CONF_BIRTH_YEAR,
    CONF_HEIGHT,
    CONF_INITIAL_WEIGHT,
    CONF_SEND_USER_DATA,
    CONF_SEX,
    CONF_TOLERANCE,
    COOLDOWN_AFTER_MEASUREMENT,
    DEFAULT_SEND_USER_DATA,
    DEFAULT_TOLERANCE_KG,
    DOMAIN,
    FAILURES_BEFORE_WARNING,
    IMPEDANCE_MAX,
    IMPEDANCE_MIN,
    MIN_ATTEMPT_SPACING,
    MIN_PERSON_WEIGHT_KG,
    POLICY_TICK,
    RETRY_INTERVAL_MAX,
    RETRY_INTERVAL_MIN,
    SEX_MALE,
    STORAGE_KEY,
    STORAGE_VERSION,
    SUBENTRY_TYPE_PERSON,
    WAKE_GAP,
)
from .matching import Candidate, match_person

_LOGGER = logging.getLogger(__name__)

# Scale clock values before this are treated as "clock not set"
EARLIEST_PLAUSIBLE_TS = 1_420_070_400  # 2015-01-01

type LepulseConfigEntry = ConfigEntry[LepulseScaleCoordinator]


@dataclass(frozen=True, slots=True)
class PersonProfile:
    """A person configured as config subentry."""

    person_id: str
    name: str
    height_cm: int
    birth_year: int
    male: bool
    initial_weight_kg: float | None

    def age(self, at: datetime | None = None) -> int:
        """Age in years at the given time (birth year resolution)."""
        year = (at or datetime.now(UTC)).year
        return year - self.birth_year


@dataclass(slots=True)
class Measurement:
    """A stored weigh-in, possibly with derived body composition."""

    timestamp: float
    weight_kg: float
    impedance: int | None = None
    pulse: int | None = None
    history: bool = False
    person_id: str | None = None
    bmi: float | None = None
    body: dict[str, float] | None = None
    # When the body values were measured; older than ``timestamp`` if they were
    # carried over from an earlier weigh-in with impedance
    body_timestamp: float | None = None

    @property
    def measured_at(self) -> datetime:
        """Timestamp as aware datetime."""
        return datetime.fromtimestamp(self.timestamp, UTC)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Measurement:
        """Restore from storage."""
        return cls(
            timestamp=float(data["timestamp"]),
            weight_kg=float(data["weight_kg"]),
            impedance=data.get("impedance"),
            pulse=data.get("pulse"),
            history=bool(data.get("history", False)),
            person_id=data.get("person_id"),
            bmi=data.get("bmi"),
            body=data.get("body"),
            body_timestamp=data.get("body_timestamp"),
        )


def _restore_measurement(raw: Any) -> Measurement | None:
    """Restore one stored record; a damaged one must not block the whole setup."""
    try:
        return Measurement.from_dict(raw)
    except (AttributeError, KeyError, TypeError, ValueError) as err:
        _LOGGER.warning("Ignoring a damaged stored measurement (%s)", type(err).__name__)
        return None


def measurement_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the store with the measurements of a config entry."""
    return Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry_id}")


@dataclass(slots=True)
class ScaleData:
    """Everything the entities read."""

    measurements: dict[str, Measurement] = field(default_factory=dict)
    unassigned: Measurement | None = None
    live_weight_kg: float | None = None
    live_state: int | None = None
    connected: bool = False
    last_session: dict[str, Any] | None = None


def profiles_from_entry(entry: ConfigEntry) -> list[PersonProfile]:
    """Build person profiles from the entry's subentries (stable order)."""
    profiles = []
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_PERSON:
            continue
        data = subentry.data
        initial = data.get(CONF_INITIAL_WEIGHT)
        profiles.append(
            PersonProfile(
                person_id=subentry.subentry_id,
                name=data.get(CONF_NAME, subentry.title),
                height_cm=int(data[CONF_HEIGHT]),
                birth_year=int(data[CONF_BIRTH_YEAR]),
                male=data.get(CONF_SEX) == SEX_MALE,
                initial_weight_kg=float(initial) if initial else None,
            )
        )
    return profiles


def build_measurement(
    reading: protocol.Reading,
    timestamp: float,
    person: PersonProfile | None,
) -> Measurement:
    """Turn a protocol reading into a measurement, with body values if possible."""
    weight = round(reading.kg, 2)
    measurement = Measurement(
        timestamp=timestamp,
        weight_kg=weight,
        impedance=reading.impedance,
        pulse=reading.pulse,
        history=reading.history,
        person_id=person.person_id if person else None,
    )
    if person is None:
        return measurement
    measurement.bmi = body.bmi(weight, person.height_cm)
    if reading.impedance:
        composition = body.estimate(
            weight_kg=weight,
            height_cm=person.height_cm,
            age=person.age(datetime.fromtimestamp(timestamp, UTC)),
            male=person.male,
            impedance_ohm=reading.impedance,
            impedance_min=IMPEDANCE_MIN,
            impedance_max=IMPEDANCE_MAX,
        )
        if composition is not None:
            measurement.body = asdict(composition)
            measurement.body_timestamp = timestamp
    return measurement


class LepulseScaleCoordinator(DataUpdateCoordinator[ScaleData]):
    """Owns the connection policy, the BLE client and the stored measurements."""

    config_entry: LepulseConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LepulseConfigEntry) -> None:
        """Set up coordinator state (no I/O)."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.data[CONF_ADDRESS]}",
            update_interval=None,
        )
        self.address: str = entry.data[CONF_ADDRESS]
        self.client = LepulseScaleClient(self.address)
        self.policy = ConnectPolicy(
            min_interval=RETRY_INTERVAL_MIN,
            max_interval=RETRY_INTERVAL_MAX,
            wake_gap=WAKE_GAP,
            min_spacing=MIN_ATTEMPT_SPACING,
            cooldown=COOLDOWN_AFTER_MEASUREMENT,
            adv_fresh=ADV_FRESH,
            burst_retry_spacing=BURST_RETRY_SPACING,
            burst_retries=BURST_RETRIES,
        )
        self.profiles = profiles_from_entry(entry)
        self.device_info_raw: bytes | None = None
        self.last_rssi: int | None = None
        self.last_source: str | None = None
        self._failed_sessions = 0
        self._connected_via: ConnectPath | None = None
        self._was_connected = False
        self._last_packet_time: float | None = None
        self._last_route: str | None = None  # source of the last known successful route
        self._store = measurement_store(hass, entry.entry_id)
        # Profile weight each person had when their reference was last settled; a
        # different one in the profile means the user corrected it afterwards
        self._settled_initial: dict[str, float | None] = {}
        self.data = ScaleData()

    @property
    def tolerance_kg(self) -> float:
        """Matching tolerance from the options."""
        return float(self.config_entry.options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE_KG))

    @property
    def send_user_data(self) -> bool:
        """Whether the 0xB1/0xB2 user frames are sent."""
        return bool(self.config_entry.options.get(CONF_SEND_USER_DATA, DEFAULT_SEND_USER_DATA))

    def profile(self, person_id: str | None) -> PersonProfile | None:
        """Return the profile with this id."""
        return next((p for p in self.profiles if p.person_id == person_id), None)

    def reference_kg(self, person: PersonProfile) -> float | None:
        """Weight that new weigh-ins of this person are compared with.

        Normally the last assigned weigh-in. If the approximate weight in the profile
        was changed since then, that one counts until the next assigned weigh-in.
        """
        last = self.data.measurements.get(person.person_id)
        if last is None:
            return person.initial_weight_kg
        initial = person.initial_weight_kg
        if initial is not None and initial != self._settled_initial.get(person.person_id, initial):
            return initial
        return last.weight_kg

    async def _async_setup(self) -> None:
        """Load stored measurements (called once by first refresh)."""
        stored = await self._store.async_load() or {}
        known = {p.person_id for p in self.profiles}
        for person_id, raw in stored.get("measurements", {}).items():
            if person_id in known and (restored := _restore_measurement(raw)):
                self.data.measurements[person_id] = restored
        if raw_unassigned := stored.get("unassigned"):
            self.data.unassigned = _restore_measurement(raw_unassigned)
        settled = stored.get("settled_initial", {})
        self._settled_initial = {
            p.person_id: settled.get(p.person_id, p.initial_weight_kg) for p in self.profiles
        }
        if self._settled_initial != settled:
            self._store.async_delay_save(self._stored_payload, 1.0)

    async def _async_update_data(self) -> ScaleData:
        """Nothing to poll; data is pushed by BLE sessions."""
        return self.data

    def _stored_payload(self) -> dict[str, Any]:
        return {
            "measurements": {pid: asdict(m) for pid, m in self.data.measurements.items()},
            "unassigned": asdict(self.data.unassigned) if self.data.unassigned else None,
            "settled_initial": dict(self._settled_initial),
        }

    async def async_save(self) -> None:
        """Write pending measurements now; a reload would otherwise read the old file."""
        await self._store.async_save(self._stored_payload())

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Start listening for advertisements; returns the unsubscribe callback."""
        unsubs: list[Callable[[], None]] = [
            bluetooth.async_register_callback(
                self.hass,
                self._async_on_advertisement,
                bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=True),
                # Everything needed is in the plain advertisement; ACTIVE would make
                # Home Assistant schedule extra active scans on every proxy
                bluetooth.BluetoothScanningMode.PASSIVE,
            ),
            bluetooth.async_track_unavailable(
                self.hass, self._async_on_unavailable, self.address, connectable=True
            ),
            async_track_time_interval(self.hass, self._async_tick, timedelta(seconds=POLICY_TICK)),
        ]

        @callback
        def _unsub() -> None:
            for unsub in unsubs:
                unsub()

        return _unsub

    @callback
    def _async_note_packet(self, service_info: bluetooth.BluetoothServiceInfoBleak) -> None:
        """Feed a packet into the policy once, whether the callback or the poll saw it first."""
        if self._last_packet_time is not None and service_info.time <= self._last_packet_time:
            return
        self._last_packet_time = service_info.time
        self.last_rssi = service_info.rssi
        self.last_source = service_info.source
        self.policy.note_advertisement(service_info.time)

    @callback
    def _async_on_advertisement(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        self._async_note_packet(service_info)
        self._async_maybe_connect(time.monotonic(), visible=True)

    @callback
    def _async_on_unavailable(self, _service_info: bluetooth.BluetoothServiceInfoBleak) -> None:
        self.policy.note_unavailable()

    @callback
    def _async_tick(self, _now: datetime) -> None:
        # Home Assistant does not call callbacks for repeated identical packets (the
        # scale sends the same one all the time), but it still updates the stored time
        info = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        if info is not None:
            self._async_note_packet(info)
        visible = bluetooth.async_address_present(self.hass, self.address, connectable=True)
        self._async_maybe_connect(time.monotonic(), visible=visible)

    @callback
    def _async_maybe_connect(self, now: float, *, visible: bool) -> None:
        if not self.policy.should_connect(now, visible=visible):
            return
        self.policy.session_started(now)
        if self.policy.in_retry:
            _LOGGER.debug(
                "Retrying inside the burst (%d/%d)",
                self.policy.retries_done,
                self.policy.burst_retries,
            )
        self.config_entry.async_create_background_task(
            self.hass, self._async_session(), f"{DOMAIN} session {self.address}"
        )

    def _user_data(self) -> UserData | None:
        """User frames for the scale, or None if disabled / no usable profile."""
        if not self.send_user_data:
            return None
        users: list[tuple[PersonProfile, protocol.ScaleUser]] = []
        for person in self.profiles:
            if not 1 <= person.height_cm <= 255:
                continue
            users.append(
                (
                    person,
                    protocol.ScaleUser(
                        height_cm=person.height_cm,
                        age=person.age(),
                        male=person.male,
                        weight_kg=self.reference_kg(person),
                    ),
                )
            )
        if not users:
            return None
        # The person who weighed most recently is the most likely next user
        current = max(
            users,
            key=lambda item: (
                m.timestamp if (m := self.data.measurements.get(item[0].person_id)) else 0
            ),
        )
        # The list has only three places. The current user must be in it, and comes first
        # like in the vendor app (0xB1 names slot 1)
        others = [user for person, user in users if person is not current[0]]
        return UserData(current=current[1], all_users=[current[1], *others])

    def _log_session_failure(
        self, err: ScaleConnectionError, paths: list[ConnectPath], failed: dict[str, int]
    ) -> None:
        """Warn once when sessions keep failing, debug for the rest."""
        self._failed_sessions += 1
        level = logging.DEBUG
        if self._failed_sessions == FAILURES_BEFORE_WARNING:
            level = logging.WARNING
        _LOGGER.log(
            level,
            "Session with %s failed (%d in a row, paths: %s): %s",
            self.address,
            self._failed_sessions,
            describe(paths, failed),
            err,
        )

    def _log_session_ok(self, result: SessionResult | None) -> None:
        """Log once at info when sessions work again after a warning."""
        if result is None:
            return
        if self._failed_sessions >= FAILURES_BEFORE_WARNING:
            _LOGGER.info("Session with %s works again", self.address)
        self._failed_sessions = 0

    @callback
    def _async_on_connected(self, paths: list[ConnectPath]) -> None:
        """Remember which proxy holds the connection (best effort)."""
        self._was_connected = True
        self._connected_via = connected_path(paths, self.address)
        self.data.connected = True
        self.async_update_listeners()

    def _log_route(self, paths: list[ConnectPath]) -> None:
        """Tell at info level when the route changed to a proxy that is not the strongest."""
        via, best = self._connected_via, best_path(paths)
        if via is None:
            return
        changed = via.source != self._last_route
        self._last_route = via.source
        if changed and best is not None and via.source != best.source:
            _LOGGER.info(
                "Connected to %s via %s, not via the strongest path %s (%s dBm)",
                self.address,
                via.name,
                best.name,
                best.rssi,
            )

    async def _async_session(self) -> None:
        """Run one BLE session and feed the policy with the outcome."""
        result: SessionResult | None = None
        error: str | None = None
        paths: list[ConnectPath] = []
        failed: dict[str, int] = {}
        attempts: int | None = None
        self._connected_via = None
        self._was_connected = False
        connect_failed = False
        try:
            devices = bluetooth.async_scanner_devices_by_address(
                self.hass, self.address, connectable=True
            )
            paths = build_paths(devices, self.address)
            usable = [path for path in paths if path.usable]
            if usable:
                paths = usable  # proxies with every slot taken only distract
            elif paths:
                _LOGGER.debug("All proxies for %s report full slots, trying anyway", self.address)
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if ble_device is None or not paths:
                error = "no_connectable_path"
                _LOGGER.debug("No connectable path to %s, skipping the session", self.address)
                return
            attempts = connect_attempts(len(usable))
            _LOGGER.debug(
                "Connecting to %s, paths: %s, up to %d attempts",
                self.address,
                describe(paths, {}),
                attempts,
            )
            result = await self.client.async_run_session(
                ble_device,
                user_data=self._user_data(),
                on_live=self._on_live,
                on_reading=self._on_reading,
                max_attempts=attempts,
                on_connected=lambda: self._async_on_connected(paths),
            )
        except ScaleConnectionError as err:
            error = str(err)
            connect_failed = not self._was_connected
            failed = failed_paths(paths, self.address)
            self._log_session_failure(err, paths, failed)
        except Exception as err:
            error = f"unexpected {type(err).__name__}"
            connect_failed = not self._was_connected
            _LOGGER.exception("Unexpected error in the session with %s", self.address)
        else:
            failed = failed_paths(paths, self.address)
            self._log_route(paths)
            self._log_session_ok(result)
        finally:
            self.policy.session_finished(
                time.monotonic(),
                saw_weight=bool(result and result.saw_weight),
                got_result=bool(result and result.got_result),
                skipped=error == "no_connectable_path",
                connect_failed=connect_failed,
            )
            if result is not None and result.device_info is not None:
                self.device_info_raw = result.device_info
            self.data.connected = False
            self.data.live_weight_kg = None
            self.data.live_state = None
            via = self._connected_via
            self.data.last_session = {
                "ended": datetime.now(UTC).isoformat(),
                "error": error,
                "end_reason": result.end_reason if result else None,
                "frames_in": result.frames_in if result else 0,
                "frames_out": result.frames_out if result else 0,
                "bad_frames": result.bad_frames if result else 0,
                "readings": len(result.readings) if result else 0,
                "saw_weight": bool(result and result.saw_weight),
                "paths": [path.as_dict() for path in paths],
                "attempts_allowed": attempts,
                "failed_paths": [
                    {"source": p.source, "name": p.name, "failed": failed[p.source]}
                    for p in paths
                    if p.source in failed
                ],
                "connected_via": {"source": via.source, "name": via.name} if via else None,
            }
            self.async_set_updated_data(self.data)

    @callback
    def _on_live(self, live: protocol.LiveWeight) -> None:
        weight = round(live.kg, 2)
        if (weight, live.state) == (self.data.live_weight_kg, self.data.live_state):
            return  # the scale repeats its value several times per second
        self.data.live_weight_kg = weight
        self.data.live_state = live.state
        self.async_update_listeners()

    @callback
    def _on_reading(self, reading: protocol.Reading) -> None:
        self.async_handle_reading(reading, now=time.time())

    @callback
    def async_handle_reading(self, reading: protocol.Reading, *, now: float) -> Measurement | None:
        """Assign a reading to a person and store it; returns the stored measurement."""
        if reading.kg < MIN_PERSON_WEIGHT_KG:
            _LOGGER.debug("Ignoring light weigh-in %.2f kg (object/pet?)", reading.kg)
            return None
        timestamp = now
        if reading.history and reading.timestamp is not None:
            if EARLIEST_PLAUSIBLE_TS <= reading.timestamp <= now + 86_400:
                # The scale clock may run ahead; nothing was measured in the future
                timestamp = min(float(reading.timestamp), now)
            else:
                _LOGGER.debug("Scale clock not set (%s), using now", reading.timestamp)

        candidates = [Candidate(p.person_id, self.reference_kg(p)) for p in self.profiles]
        person = self.profile(match_person(reading.kg, candidates, self.tolerance_kg))

        previous = self.data.measurements.get(person.person_id) if person else self.data.unassigned
        if reading.history and previous is not None and timestamp <= previous.timestamp:
            _LOGGER.debug("Skipping history record older than the last known measurement")
            return None

        measurement = build_measurement(reading, timestamp, person)
        if person is not None and measurement.body is None and previous and previous.body:
            # No impedance this time: keep the last body values (weight/BMI update)
            measurement.body = previous.body
            measurement.body_timestamp = previous.body_timestamp or previous.timestamp
        if person is not None:
            self.data.measurements[person.person_id] = measurement
            self._settled_initial[person.person_id] = person.initial_weight_kg
        else:
            self.data.unassigned = measurement
        self._store.async_delay_save(self._stored_payload, 1.0)
        self.async_set_updated_data(self.data)
        return measurement
