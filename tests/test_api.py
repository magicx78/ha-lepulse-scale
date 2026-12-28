"""BLE session tests with a fake bleak client."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from bleak.backends.device import BLEDevice
from bleak.exc import BleakCharacteristicNotFoundError, BleakError
from homeassistant.core import HomeAssistant
import pytest

from custom_components.lepulse_scale import api, protocol
from custom_components.lepulse_scale.const import (
    CHAR_LIVE_UUID,
    CHAR_RESULT_UUID,
    CHAR_WRITE_UUID,
    CONNECT_ATTEMPTS,
)

from .test_protocol import A1, A2_EMPTY, A2_SETTLING, A3_FULL, A4

DEVICE = BLEDevice("AA:BB:CC:DD:EE:FF", "F4", None)


class FakeClient:
    """Feeds scripted frames to the notify handler."""

    def __init__(self, script: list[bytes], *, delay: float = 0.0) -> None:
        self.script = script
        self.delay = delay
        self.written: list[bytes] = []
        self.handlers: dict[str, object] = {}
        self.disconnected = False

    async def start_notify(self, uuid: str, handler) -> None:
        self.handlers[uuid] = handler
        if uuid == CHAR_LIVE_UUID:
            asyncio.get_running_loop().create_task(self._play())

    async def _play(self) -> None:
        for frame in self.script:
            await asyncio.sleep(self.delay)
            uuid = CHAR_LIVE_UUID if frame[3] == 0xA2 else CHAR_RESULT_UUID
            self.handlers[uuid](None, bytearray(frame))

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool) -> None:
        assert uuid == CHAR_WRITE_UUID
        assert response is True
        self.written.append(bytes(data))

    async def disconnect(self) -> None:
        self.disconnected = True


def user_data() -> api.UserData:
    alex = protocol.ScaleUser(185, 45, True, 90.0)
    sam = protocol.ScaleUser(165, 40, False, 60.0)
    return api.UserData(current=alex, all_users=[alex, sam])


async def run(client: FakeClient, data: api.UserData | None = None):
    live: list[protocol.LiveWeight] = []
    readings: list[protocol.Reading] = []
    with (
        patch.object(api, "establish_connection", AsyncMock(return_value=client)),
        patch.object(api, "RESULT_GRACE", 0.05),
        patch.object(api, "IDLE_TIMEOUT", 0.3),
    ):
        result = await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE, user_data=data, on_live=live.append, on_reading=readings.append
        )
    return result, live, readings


async def test_full_session_acks_and_user_frames() -> None:
    corrupt = A3_FULL[:19] + bytes(((A3_FULL[19] + 1) & 0x1F,))
    client = FakeClient([A1, A4, A4, A2_SETTLING, corrupt, A3_FULL, A3_FULL])
    result, live, readings = await run(client, user_data())

    types = [frame[3] for frame in client.written]
    # ack A1, B1, B2, ack A4, ack A4 (retransmission), ack A3, ack A3 (retransmission)
    assert types == [0xB0, 0xB1, 0xB2, 0xB0, 0xB0, 0xB0, 0xB0]
    assert [frame[0] for frame in client.written] == list(range(7))
    assert client.written[0][4] == 0  # acks A1 seq 0
    assert client.written[3][4] == 1  # acks A4 seq 1
    assert all(protocol.is_valid(frame) for frame in client.written)
    assert client.written[2][4] == 2  # two users in B2

    assert [r.history for r in readings] == [True, False]
    assert readings[1].impedance == 512
    assert live[0].grams == 75000
    assert result.saw_weight
    assert result.got_result
    assert result.bad_frames == 1
    assert result.end_reason == "complete"
    assert client.disconnected


async def test_session_without_user_data_only_acks() -> None:
    client = FakeClient([A1, A2_SETTLING, A3_FULL])
    result, _, _ = await run(client, None)
    assert [frame[3] for frame in client.written] == [0xB0, 0xB0]
    assert result.got_result


async def test_idle_session_ends() -> None:
    client = FakeClient([A1, A2_EMPTY])
    result, live, readings = await run(client, None)
    assert result.end_reason == "idle"
    assert not result.saw_weight
    assert readings == []
    assert live[0].grams == 0


async def test_scale_disconnect_ends_session() -> None:
    client = FakeClient([A1])
    live: list = []
    captured = {}

    async def fake_connect(*args, **kwargs):
        captured["cb"] = kwargs["disconnected_callback"]
        return client

    with patch.object(api, "establish_connection", fake_connect):
        task = asyncio.create_task(
            api.LepulseScaleClient(DEVICE.address).async_run_session(
                DEVICE, user_data=None, on_live=live.append, on_reading=live.append
            )
        )
        await asyncio.sleep(0.05)
        captured["cb"](client)
        result = await task
    assert result.end_reason == "disconnected_by_scale"


async def test_connect_failure_raises() -> None:
    with (
        patch.object(api, "establish_connection", AsyncMock(side_effect=BleakError("x"))),
        pytest.raises(api.ScaleConnectionError),
    ):
        await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE, user_data=None, on_live=print, on_reading=print
        )


async def test_connect_gets_attempts_and_reports_connected() -> None:
    client = FakeClient([A1, A2_EMPTY])
    connect = AsyncMock(return_value=client)
    connected: list[bool] = []
    with (
        patch.object(api, "establish_connection", connect),
        patch.object(api, "IDLE_TIMEOUT", 0.1),
    ):
        await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE,
            user_data=None,
            on_live=print,
            on_reading=print,
            max_attempts=6,
            on_connected=lambda: connected.append(True),
        )
    assert connect.call_args.kwargs["max_attempts"] == 6
    assert connected == [True]


async def test_connect_attempts_default() -> None:
    connect = AsyncMock(return_value=FakeClient([A2_EMPTY]))
    with (
        patch.object(api, "establish_connection", connect),
        patch.object(api, "IDLE_TIMEOUT", 0.1),
    ):
        await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE, user_data=None, on_live=print, on_reading=print
        )
    assert connect.call_args.kwargs["max_attempts"] == CONNECT_ATTEMPTS


async def test_connect_budget_ends_in_connection_error() -> None:
    async def hang(*args, **kwargs):
        await asyncio.sleep(10)

    with (
        patch.object(api, "establish_connection", hang),
        patch.object(api, "CONNECT_BUDGET", 0.05),
        pytest.raises(api.ScaleConnectionError, match=r"connect budget 0\.05 s exceeded"),
    ):
        await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE, user_data=None, on_live=print, on_reading=print
        )


async def test_connect_error_without_message_names_its_type() -> None:
    with (
        patch.object(api, "establish_connection", AsyncMock(side_effect=TimeoutError())),
        pytest.raises(api.ScaleConnectionError, match="connect failed: TimeoutError"),
    ):
        await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE, user_data=None, on_live=print, on_reading=print
        )


async def test_failing_on_connected_does_not_drop_the_session() -> None:
    def broken() -> None:
        raise RuntimeError("diagnostics bug")

    client = FakeClient([A1, A2_SETTLING, A3_FULL])
    with (
        patch.object(api, "establish_connection", AsyncMock(return_value=client)),
        patch.object(api, "RESULT_GRACE", 0.05),
        patch.object(api, "IDLE_TIMEOUT", 0.3),
    ):
        result = await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE, user_data=None, on_live=print, on_reading=print, on_connected=broken
        )
    assert result.got_result


async def test_cancel_while_connecting_is_not_swallowed() -> None:
    async def hang(*args, **kwargs):
        await asyncio.sleep(10)

    with patch.object(api, "establish_connection", hang):
        task = asyncio.create_task(
            api.LepulseScaleClient(DEVICE.address).async_run_session(
                DEVICE, user_data=None, on_live=print, on_reading=print
            )
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


def test_utc_offset_is_int() -> None:
    assert isinstance(api.utc_offset_minutes(), int)


async def test_utc_offset_follows_home_assistant(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Asia/Kolkata")
    assert api.utc_offset_minutes() == 330


async def test_result_survives_a_link_lost_during_the_ack() -> None:
    client = FakeClient([A3_FULL])
    client.write_gatt_char = AsyncMock(side_effect=BleakError("link lost"))
    result, _, readings = await run(client, None)
    assert [r.impedance for r in readings] == [512]
    assert result.got_result


async def test_reading_is_handed_over_before_the_ack() -> None:
    order: list[str] = []
    client = FakeClient([A4])
    client.write_gatt_char = AsyncMock(side_effect=lambda *a, **k: order.append("ack"))
    with (
        patch.object(api, "establish_connection", AsyncMock(return_value=client)),
        patch.object(api, "IDLE_TIMEOUT", 0.1),
    ):
        await api.LepulseScaleClient(DEVICE.address).async_run_session(
            DEVICE, user_data=None, on_live=print, on_reading=lambda _r: order.append("reading")
        )
    assert order == ["reading", "ack"]


async def test_missing_characteristic_clears_the_service_cache() -> None:
    client = FakeClient([])
    client.start_notify = AsyncMock(side_effect=BleakCharacteristicNotFoundError(CHAR_LIVE_UUID))
    client.clear_cache = AsyncMock()
    with pytest.raises(api.ScaleConnectionError):
        await run(client, None)
    client.clear_cache.assert_awaited_once()
    assert client.disconnected
