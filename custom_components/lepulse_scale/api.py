"""BLE session with the scale. All radio traffic of the integration lives here."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import time

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.exc import BleakCharacteristicNotFoundError, BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.util import dt as dt_util

from . import protocol
from .const import (
    CHAR_LIVE_UUID,
    CHAR_RESULT_UUID,
    CHAR_WRITE_UUID,
    CONNECT_ATTEMPTS,
    CONNECT_BUDGET,
    IDLE_TIMEOUT,
    RESULT_GRACE,
    SESSION_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)


class ScaleConnectionError(Exception):
    """Connecting to or talking with the scale failed."""


@dataclass(slots=True)
class UserData:
    """User frames to send after the device info handshake."""

    current: protocol.ScaleUser
    all_users: list[protocol.ScaleUser]


@dataclass(slots=True)
class SessionResult:
    """What happened during one connection."""

    saw_weight: bool = False
    readings: list[protocol.Reading] = field(default_factory=list)
    device_info: bytes | None = None
    frames_in: int = 0
    frames_out: int = 0
    bad_frames: int = 0
    end_reason: str = ""

    @property
    def got_result(self) -> bool:
        """True if a live 0xA3 result arrived."""
        return any(not reading.history for reading in self.readings)


def utc_offset_minutes() -> int:
    """Return the current UTC offset of Home Assistant's time zone in minutes (DST aware).

    The time zone of the process can differ from the configured one (containers).
    """
    offset = dt_util.now().utcoffset()
    return round(offset.total_seconds() / 60) if offset else 0


class LepulseScaleClient:
    """Runs one short connection: handshake, collect readings, disconnect."""

    def __init__(self, address: str) -> None:
        """Store the scale address."""
        self.address = address

    async def async_run_session(
        self,
        ble_device: BLEDevice,
        *,
        user_data: UserData | None,
        on_live: Callable[[protocol.LiveWeight], None],
        on_reading: Callable[[protocol.Reading], None],
        max_attempts: int = CONNECT_ATTEMPTS,
        on_connected: Callable[[], None] | None = None,
    ) -> SessionResult:
        """Connect, run the protocol and disconnect again."""
        result = SessionResult()
        queue: asyncio.Queue[bytes | None] = asyncio.Queue()

        def _on_disconnect(_client: BleakClient) -> None:
            queue.put_nowait(None)

        def _on_notify(_char: BleakGATTCharacteristic, data: bytearray) -> None:
            queue.put_nowait(bytes(data))

        try:
            async with asyncio.timeout(CONNECT_BUDGET) as budget:
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    ble_device,
                    ble_device.name or self.address,
                    disconnected_callback=_on_disconnect,
                    max_attempts=max_attempts,
                )
        except (BleakError, TimeoutError) as err:
            if budget.expired():
                raise ScaleConnectionError(f"connect budget {CONNECT_BUDGET:g} s exceeded") from err
            raise ScaleConnectionError(f"connect failed: {str(err) or type(err).__name__}") from err

        try:
            if on_connected is not None:
                try:
                    on_connected()
                except Exception:
                    _LOGGER.debug("on_connected callback failed", exc_info=True)
            # Same subscription order as the vendor app: indications, then notify
            await client.start_notify(CHAR_RESULT_UUID, _on_notify)
            await client.start_notify(CHAR_LIVE_UUID, _on_notify)
            await self._async_exchange(client, queue, result, user_data, on_live, on_reading)
        except (BleakError, TimeoutError) as err:
            if isinstance(err, BleakCharacteristicNotFoundError):
                # Outdated cached services would fail every later session as well
                await client.clear_cache()
            if not result.readings:
                raise ScaleConnectionError(f"session failed: {err}") from err
            _LOGGER.debug("Session ended with error after readings: %s", err)
        finally:
            try:
                await client.disconnect()
            except (BleakError, TimeoutError) as err:
                _LOGGER.debug("Disconnect failed: %s", err)
        return result

    async def _async_exchange(
        self,
        client: BleakClient,
        queue: asyncio.Queue[bytes | None],
        result: SessionResult,
        user_data: UserData | None,
        on_live: Callable[[protocol.LiveWeight], None],
        on_reading: Callable[[protocol.Reading], None],
    ) -> None:
        """Process incoming frames until the session is complete."""
        loop = asyncio.get_running_loop()
        sequencer = protocol.Sequencer()
        start = loop.time()
        hard_deadline = start + SESSION_TIMEOUT
        last_activity = start
        grace_deadline: float | None = None
        seen: set[tuple[int, int]] = set()

        async def _write(frame: bytes) -> None:
            await client.write_gatt_char(CHAR_WRITE_UUID, frame, response=True)
            result.frames_out += 1

        while True:
            now = loop.time()
            # Idle: nothing on the scale (or nothing any more) for IDLE_TIMEOUT
            deadline = min(hard_deadline, last_activity + IDLE_TIMEOUT)
            if grace_deadline is not None:
                deadline = min(deadline, grace_deadline)
            if now >= deadline:
                if grace_deadline is not None and now >= grace_deadline:
                    result.end_reason = "complete"
                elif now >= hard_deadline:
                    result.end_reason = "session_timeout"
                else:
                    result.end_reason = "idle"
                return
            try:
                raw = await asyncio.wait_for(queue.get(), deadline - now)
            except TimeoutError:
                continue
            if raw is None:
                result.end_reason = "disconnected_by_scale"
                return
            result.frames_in += 1
            try:
                message = protocol.decode(raw)
            except protocol.ProtocolError as err:
                result.bad_frames += 1
                _LOGGER.debug("Ignoring frame %s: %s", raw.hex(" "), err)
                continue

            if isinstance(message, protocol.Reading):
                # Hand over before the ack: the scale deletes a stored record once it is
                # acknowledged, and a link lost during the ack must not cost the result
                key = (int(message.history), message.seq)
                if key not in seen:
                    seen.add(key)
                    last_activity = loop.time()
                    result.readings.append(message)
                    on_reading(message)
                    if not message.history:
                        grace_deadline = loop.time() + RESULT_GRACE

            if protocol.needs_ack(message):
                # Retransmissions are acknowledged again, the first ack may be lost
                await _write(protocol.build_ack(sequencer.next(), message.seq))

            if isinstance(message, protocol.LiveWeight):
                if message.grams > 0:
                    result.saw_weight = True
                    last_activity = loop.time()
                on_live(message)
            elif isinstance(message, protocol.DeviceInfo):
                result.device_info = message.raw
                if user_data is not None:
                    await _write(
                        protocol.build_user_info(
                            sequencer.next(),
                            user_data.current,
                            utc_timestamp=int(time.time()),
                            utc_offset_minutes=utc_offset_minutes(),
                        )
                    )
                    await _write(
                        protocol.build_user_list(
                            sequencer.next(),
                            user_data.all_users[: protocol.MAX_USER_LIST_ENTRIES],
                        )
                    )
            elif isinstance(message, protocol.Reading):
                pass  # handled above
            elif isinstance(message, protocol.ScaleAck):
                _LOGGER.debug("Scale acked frame %s", message.acked_seq)
            else:
                _LOGGER.debug("Unhandled frame %s", raw.hex(" "))
