"""Protocol codec tests.

Fixtures keep the exact frame structure of the vendor-app capture but use
made-up values (weights, impedance, timestamps, device bytes) with freshly
computed checksums. No real measurement is contained here.
"""

from __future__ import annotations

import pytest

from custom_components.lepulse_scale import protocol


def f(hexstr: str) -> bytes:
    return bytes.fromhex(hexstr)


A1 = f("00 08 00 a1 00 12 34 56 00 07 05 00 00 00 00 00 00 00 00 09")
A2_SETTLING = f("05 07 00 a2 02 00 01 24 f8 00 00 00 00 00 00 00 00 00 00 01")
A2_MEASURING = f("01 07 00 a2 01 00 01 22 50 00 00 00 00 00 00 00 00 00 00 16")
A2_EMPTY = f("02 07 00 a2 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 03")
A3_FULL = f("01 08 00 a3 00 01 3d c6 44 02 00 00 00 00 00 00 00 00 00 0d")
A3_WEIGHT_ONLY = f("03 08 00 a3 00 01 3d f8 00 00 00 00 00 00 00 00 00 00 00 19")
A4 = f("01 0c 00 a4 67 75 2e 40 00 01 38 e4 00 01 c7 00 00 00 00 13")
A4_PULSE = f("02 0c 00 a4 67 7e 68 c0 00 01 37 22 47 01 d6 00 00 00 00 09")
A0 = f("04 03 00 a0 02 00 00 00 00 00 00 00 00 00 00 00 00 00 00 02")


@pytest.mark.parametrize(
    "frame", [A1, A2_SETTLING, A2_MEASURING, A2_EMPTY, A3_FULL, A3_WEIGHT_ONLY, A4, A4_PULSE, A0]
)
def test_checksum_valid(frame: bytes) -> None:
    assert protocol.is_valid(frame)
    assert protocol.checksum(frame) == frame[19] & 0x1F


def test_checksum_ignores_flag_bits() -> None:
    flagged = A3_FULL[:19] + bytes((A3_FULL[19] | 0x20,))
    assert protocol.is_valid(flagged)
    assert protocol.parse_frame(flagged).flags == 0x20


def test_bad_checksum_and_length() -> None:
    broken = A3_FULL[:19] + bytes(((A3_FULL[19] + 1) & 0x1F,))
    assert not protocol.is_valid(broken)
    with pytest.raises(protocol.ProtocolError):
        protocol.decode(broken)
    with pytest.raises(protocol.ProtocolError):
        protocol.decode(A3_FULL[:19])
    assert not protocol.is_valid(b"\x00" * 5)


def test_live_weight() -> None:
    msg = protocol.decode(A2_SETTLING)
    assert isinstance(msg, protocol.LiveWeight)
    assert msg.grams == 75000
    assert msg.state == protocol.LIVE_STATE_SETTLING
    assert not msg.locked
    assert protocol.decode(A2_MEASURING).kg == pytest.approx(74.32)
    assert protocol.decode(A2_EMPTY).grams == 0
    assert not protocol.needs_ack(msg)


def test_weight_mask_clears_flag_bits() -> None:
    payload = bytes((0x02, 0x00, 0x68 | 0x01, 0x24, 0xF8, 0x00))
    frame = protocol.build_frame(7, protocol.FrameType.LIVE_WEIGHT, payload)
    assert protocol.decode(frame).grams == 75000


def test_final_result_with_impedance() -> None:
    msg = protocol.decode(A3_FULL)
    assert isinstance(msg, protocol.Reading)
    assert msg.grams == 81350
    assert msg.kg == pytest.approx(81.35)
    assert msg.pulse == 68
    assert msg.impedance == 512
    assert msg.timestamp is None
    assert not msg.history
    assert protocol.needs_ack(msg)


def test_final_result_weight_only() -> None:
    msg = protocol.decode(A3_WEIGHT_ONLY)
    assert msg.grams == 81400
    assert msg.pulse is None
    assert msg.impedance is None


def test_confirmed_weight_formula() -> None:
    """u24 big-endian grams, as cross-checked against the vendor app display."""
    frame = protocol.build_frame(
        1, protocol.FrameType.FINAL_RESULT, bytes((0x00, 0x01, 0x5F, 0x90, 0, 0, 0))
    )
    assert protocol.decode(frame).kg == pytest.approx(90.0)


def test_history_record() -> None:
    msg = protocol.decode(A4)
    assert isinstance(msg, protocol.Reading)
    assert msg.history
    assert msg.timestamp == 1735732800  # 2025-01-01 12:00 UTC
    assert msg.grams == 80100
    assert msg.pulse is None
    assert msg.impedance == 455
    msg2 = protocol.decode(A4_PULSE)
    assert msg2.pulse == 71
    assert msg2.impedance == 470
    assert msg2.seq == 2


def test_device_info_and_ack() -> None:
    info = protocol.decode(A1)
    assert isinstance(info, protocol.DeviceInfo)
    assert info.raw == bytes.fromhex("00 12 34 56 00 07 05")
    assert protocol.needs_ack(info)
    ack = protocol.decode(A0)
    assert isinstance(ack, protocol.ScaleAck)
    assert ack.acked_seq == 2


def test_unknown_type_and_multipart() -> None:
    frame = protocol.build_frame(0, 0xA9, b"\x01")
    assert isinstance(protocol.decode(frame), protocol.UnknownMessage)
    part2 = bytearray(A3_FULL)
    part2[2] = 1
    assert isinstance(protocol.decode(bytes(part2)), protocol.UnknownMessage)


def test_build_ack_matches_app_format() -> None:
    # The structure of these two frames is identical to the vendor app's
    assert protocol.build_ack(0, 0) == f(
        "00 03 00 b0 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 10"
    )
    assert protocol.build_ack(3, 1) == f(
        "03 03 00 b0 01 00 00 00 00 00 00 00 00 00 00 00 00 00 00 11"
    )


def test_build_frame_limits() -> None:
    with pytest.raises(protocol.ProtocolError):
        protocol.build_frame(0, 0xB0, bytes(16))
    with pytest.raises(protocol.ProtocolError):
        protocol.build_frame(0, 0xB0, b"", flags=0x01)
    assert protocol.build_frame(0, 0xB0, b"", flags=0x20)[19] & 0xE0 == 0x20


def test_user_info_frame() -> None:
    user = protocol.ScaleUser(height_cm=175, age=40, male=True, weight_kg=81.35)
    frame = protocol.build_user_info(1, user, utc_timestamp=1763726400, utc_offset_minutes=60)
    assert frame == f("01 10 00 b1 69 20 54 40 00 3c 01 af 1f c7 a8 2f 1d 4c 0b 0b")
    assert protocol.is_valid(frame)


def test_user_info_without_weight_clears_flag() -> None:
    user = protocol.ScaleUser(height_cm=175, age=40, male=True, weight_kg=None)
    frame = protocol.build_user_info(1, user, utc_timestamp=1763726400, utc_offset_minutes=60)
    assert frame == f("01 10 00 b1 69 20 54 40 00 3c 01 af 00 00 a8 2b 1d 4c 0b 01")


def test_negative_utc_offset() -> None:
    user = protocol.ScaleUser(height_cm=175, age=40, male=False, weight_kg=60)
    frame = protocol.build_user_info(0, user, utc_timestamp=0, utc_offset_minutes=-300)
    assert frame[8:10] == (-300).to_bytes(2, "big", signed=True)
    assert frame[14] == 40  # female: sex bit clear


def test_user_list_frame() -> None:
    users = [
        protocol.ScaleUser(175, 40, True, 81.35),
        protocol.ScaleUser(162, 37, False, 60.5),
        protocol.ScaleUser(150, 12, False, 41.0),
    ]
    assert protocol.build_user_list(2, users) == f(
        "02 0e 00 b2 03 af 1f c7 a8 a2 17 a2 25 96 10 04 0c 00 00 08"
    )
    assert protocol.build_user_list(2, users[:2]) == f(
        "02 0a 00 b2 02 af 1f c7 a8 a2 17 a2 25 00 00 00 00 00 00 11"
    )
    with pytest.raises(protocol.ProtocolError):
        protocol.build_user_list(0, [])
    with pytest.raises(protocol.ProtocolError):
        protocol.build_user_list(0, users + users[:1])


def test_user_entry_validation() -> None:
    with pytest.raises(protocol.ProtocolError):
        protocol.ScaleUser(0, 40, True).encode()
    with pytest.raises(protocol.ProtocolError):
        protocol.ScaleUser(170, 40, True, 700).encode()
    assert protocol.ScaleUser(170, 200, True).encode()[3] == 0x80 | 0x7F


def test_sequencer_wraps() -> None:
    seq = protocol.Sequencer()
    values = [seq.next() for _ in range(257)]
    assert values[:3] == [0, 1, 2]
    assert values[255] == 255
    assert values[256] == 0
