"""Frame codec for the Lepulse Lescale F4 (ICOMON FI2016LB) BLE scale.

This module is intentionally free of Home Assistant and bleak imports so it can
be unit tested on its own. Everything here was derived from an HCI snoop of the
vendor app talking to a real scale; see ``docs/PROTOCOL.md`` for the evidence
and for which parts are confirmed and which are hypotheses.

Frame layout (always 20 bytes, both directions)::

    [0] seq      per-direction counter (see below)
    [1] len      number of bytes from [3] (type) up to the last payload byte
    [2] part     0x00 for single-frame messages
    [3] type     message type (0xAx scale -> host, 0xBx host -> scale)
    [4..18]      payload, zero padded
    [19] trailer low 5 bits: sum(bytes[3..18]) & 0x1F, high 3 bits: flags
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import logging

_LOGGER = logging.getLogger(__name__)

FRAME_LENGTH = 20
PAYLOAD_OFFSET = 4
MAX_PAYLOAD = 15
CHECKSUM_MASK = 0x1F
FLAGS_MASK = 0xE0
WEIGHT_MASK = 0x07FFFF

LIVE_STATE_MEASURING = 0x01
LIVE_STATE_SETTLING = 0x02
LIVE_STATE_LOCKED = 0x04

# Constant tail of the 0xB1 user frame. Copied verbatim from the vendor app
# capture; meaning unknown (identical in every captured frame).
USER_FRAME_TAIL = bytes((0x1D, 0x4C, 0x0B))
# Flags byte in the 0xB1 user frame: 0x2F with a known last weight, 0x2B when
# the app sent weight 0. Bit 0x04 is therefore assumed to mean "weight valid".
USER_FRAME_FLAGS_BASE = 0x2B
USER_FRAME_FLAG_WEIGHT_VALID = 0x04
# The 0xB2 frame carried exactly three user entries in every capture.
MAX_USER_LIST_ENTRIES = 3


class ProtocolError(ValueError):
    """Raised for frames that are not valid F4 frames."""


class FrameType(IntEnum):
    """Known message types."""

    ACK_FROM_SCALE = 0xA0
    DEVICE_INFO = 0xA1
    LIVE_WEIGHT = 0xA2
    FINAL_RESULT = 0xA3
    HISTORY_RECORD = 0xA4
    ACK_TO_SCALE = 0xB0
    USER_INFO = 0xB1
    USER_LIST = 0xB2


def checksum(frame: bytes | bytearray) -> int:
    """Return the 5-bit checksum over bytes 3..18 of a frame."""
    if len(frame) != FRAME_LENGTH:
        raise ProtocolError(f"frame must be {FRAME_LENGTH} bytes, got {len(frame)}")
    return sum(frame[3:19]) & CHECKSUM_MASK


def is_valid(frame: bytes | bytearray) -> bool:
    """Return True if the frame has the right length and checksum."""
    if len(frame) != FRAME_LENGTH:
        return False
    return (frame[19] & CHECKSUM_MASK) == checksum(frame)


@dataclass(frozen=True, slots=True)
class Frame:
    """A raw, checksum-verified frame."""

    seq: int
    length: int
    part: int
    type: int
    payload: bytes
    flags: int

    @property
    def data(self) -> bytes:
        """Return the meaningful payload bytes (without type and padding)."""
        return self.payload[: max(self.length - 1, 0)]


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """0xA1 device info frame; payload meaning is not decoded."""

    seq: int
    raw: bytes


@dataclass(frozen=True, slots=True)
class ScaleAck:
    """0xA0 acknowledgement of a frame the host sent."""

    seq: int
    acked_seq: int


@dataclass(frozen=True, slots=True)
class LiveWeight:
    """0xA2 live weight sample."""

    seq: int
    state: int
    grams: int

    @property
    def kg(self) -> float:
        """Weight in kilograms."""
        return self.grams / 1000

    @property
    def locked(self) -> bool:
        """True once the scale considers the weight stable."""
        return self.state == LIVE_STATE_LOCKED


@dataclass(frozen=True, slots=True)
class Reading:
    """A completed weigh-in: 0xA3 (live) or 0xA4 (stored history)."""

    seq: int
    status: int
    grams: int
    pulse: int | None
    impedance: int | None
    timestamp: int | None = None
    history: bool = False

    @property
    def kg(self) -> float:
        """Weight in kilograms."""
        return self.grams / 1000


@dataclass(frozen=True, slots=True)
class UnknownMessage:
    """Any other frame type."""

    seq: int
    type: int
    raw: bytes


Message = DeviceInfo | ScaleAck | LiveWeight | Reading | UnknownMessage


def parse_frame(data: bytes | bytearray) -> Frame:
    """Validate and split a raw 20-byte frame."""
    if len(data) != FRAME_LENGTH:
        raise ProtocolError(f"frame must be {FRAME_LENGTH} bytes, got {len(data)}")
    if not is_valid(data):
        raise ProtocolError(
            f"checksum mismatch: got 0x{data[19] & CHECKSUM_MASK:02x}, "
            f"expected 0x{checksum(data):02x}"
        )
    return Frame(
        seq=data[0],
        length=data[1],
        part=data[2],
        type=data[3],
        payload=bytes(data[PAYLOAD_OFFSET:19]),
        flags=data[19] & FLAGS_MASK,
    )


def _u16(buf: bytes, offset: int) -> int:
    return int.from_bytes(buf[offset : offset + 2], "big")


def _u24_weight(buf: bytes, offset: int) -> int:
    return int.from_bytes(buf[offset : offset + 3], "big") & WEIGHT_MASK


def _u32(buf: bytes, offset: int) -> int:
    return int.from_bytes(buf[offset : offset + 4], "big")


def _none_if_zero(value: int) -> int | None:
    return value or None


def decode(data: bytes | bytearray) -> Message:
    """Parse a frame received from the scale into a typed message.

    Byte offsets in the comments refer to the full 20-byte frame.
    """
    frame = parse_frame(data)
    raw = bytes(data)
    if frame.part != 0:
        return UnknownMessage(frame.seq, frame.type, raw)
    if frame.type == FrameType.LIVE_WEIGHT:
        # [4] state, [5] unknown (always 0), [6..8] grams
        return LiveWeight(frame.seq, raw[4], _u24_weight(raw, 6))
    if frame.type == FrameType.FINAL_RESULT:
        # [4] status, [5..7] grams, [8] pulse, [9..10] impedance (ohm)
        return Reading(
            seq=frame.seq,
            status=raw[4],
            grams=_u24_weight(raw, 5),
            pulse=_none_if_zero(raw[8]),
            impedance=_none_if_zero(_u16(raw, 9)),
        )
    if frame.type == FrameType.HISTORY_RECORD:
        # [4..7] unix time, [8] status, [9..11] grams, [12] pulse,
        # [13..14] impedance (ohm)
        return Reading(
            seq=frame.seq,
            status=raw[8],
            grams=_u24_weight(raw, 9),
            pulse=_none_if_zero(raw[12]),
            impedance=_none_if_zero(_u16(raw, 13)),
            timestamp=_u32(raw, 4),
            history=True,
        )
    if frame.type == FrameType.ACK_FROM_SCALE:
        return ScaleAck(frame.seq, raw[4])
    if frame.type == FrameType.DEVICE_INFO:
        return DeviceInfo(frame.seq, frame.data)
    return UnknownMessage(frame.seq, frame.type, raw)


def needs_ack(message: Message) -> bool:
    """Return True for scale messages the host must confirm with 0xB0.

    The scale repeats 0xA1/0xA3/0xA4 until they are acknowledged; stored
    history records are only removed from the scale after the ack.
    """
    return isinstance(message, (DeviceInfo, Reading))


def build_frame(seq: int, frame_type: int, payload: bytes, flags: int = 0) -> bytes:
    """Build a 20-byte host -> scale frame."""
    if len(payload) > MAX_PAYLOAD:
        raise ProtocolError(f"payload too long: {len(payload)} > {MAX_PAYLOAD}")
    if flags & ~FLAGS_MASK:
        raise ProtocolError("flags may only use the top three bits")
    frame = bytearray(FRAME_LENGTH)
    frame[0] = seq & 0xFF
    frame[1] = len(payload) + 1
    frame[2] = 0
    frame[3] = frame_type & 0xFF
    frame[PAYLOAD_OFFSET : PAYLOAD_OFFSET + len(payload)] = payload
    frame[19] = (sum(frame[3:19]) & CHECKSUM_MASK) | flags
    return bytes(frame)


def build_ack(seq: int, acked_seq: int, flags: int = 0) -> bytes:
    """Build the 0xB0 acknowledgement for a scale frame with ``acked_seq``."""
    return build_frame(seq, FrameType.ACK_TO_SCALE, bytes((acked_seq & 0xFF, 0)), flags)


@dataclass(frozen=True, slots=True)
class ScaleUser:
    """User data as the scale understands it (one 4-byte entry)."""

    height_cm: int
    age: int
    male: bool
    weight_kg: float | None = None

    def encode(self) -> bytes:
        """Encode as ``[height][weight u16 BE, 10 g][sex<<7 | age]``."""
        if not 1 <= self.height_cm <= 255:
            raise ProtocolError(f"height out of range: {self.height_cm}")
        weight = round((self.weight_kg or 0) * 100)
        if not 0 <= weight <= 0xFFFF:
            raise ProtocolError(f"weight out of range: {self.weight_kg}")
        sex_age = (0x80 if self.male else 0x00) | max(0, min(self.age, 0x7F))
        return bytes((self.height_cm,)) + weight.to_bytes(2, "big") + bytes((sex_age,))


def build_user_info(
    seq: int,
    user: ScaleUser,
    *,
    utc_timestamp: int,
    utc_offset_minutes: int,
    user_slot: int = 1,
    flags: int = 0,
) -> bytes:
    """Build the 0xB1 frame (clock + current user), as sent by the vendor app.

    Payload: ``[unix time u32][utc offset min i16][slot][user entry 4 B]
    [flags][1D 4C 0B]``. Field meanings except the tail are inferred from the
    capture; see docs/PROTOCOL.md.
    """
    user_flags = USER_FRAME_FLAGS_BASE
    if user.weight_kg:
        user_flags |= USER_FRAME_FLAG_WEIGHT_VALID
    payload = (
        (utc_timestamp & 0xFFFFFFFF).to_bytes(4, "big")
        + utc_offset_minutes.to_bytes(2, "big", signed=True)
        + bytes((user_slot & 0xFF,))
        + user.encode()
        + bytes((user_flags,))
        + USER_FRAME_TAIL
    )
    return build_frame(seq, FrameType.USER_INFO, payload, flags)


def build_user_list(seq: int, users: list[ScaleUser], flags: int = 0) -> bytes:
    """Build the 0xB2 frame: ``[count]`` followed by up to three user entries."""
    if not users:
        raise ProtocolError("user list must not be empty")
    if len(users) > MAX_USER_LIST_ENTRIES:
        raise ProtocolError(f"at most {MAX_USER_LIST_ENTRIES} users fit into 0xB2")
    payload = bytes((len(users),)) + b"".join(user.encode() for user in users)
    return build_frame(seq, FrameType.USER_LIST, payload, flags)


class Sequencer:
    """Counter for outgoing frames; starts at 0 for every connection."""

    def __init__(self) -> None:
        """Initialise at zero."""
        self._next = 0

    def next(self) -> int:
        """Return the next sequence number."""
        value = self._next
        self._next = (self._next + 1) & 0xFF
        return value
