"""Check protocol.py against a decoded HCI snoop of the vendor app.

Usage: python scripts/verify_capture.py research/snoop_f4.txt

The capture is personal health data and is not part of the repository. This
script only prints aggregate results plus decoded frame types, so its output
can be shared without the raw values (use --verbose to see them locally).
"""

from __future__ import annotations

import argparse
from collections import Counter
import importlib.util
import logging
from pathlib import Path
import sys

_LOGGER = logging.getLogger(__name__)

_PROTOCOL = (
    Path(__file__).resolve().parent.parent / "custom_components" / "lepulse_scale" / "protocol.py"
)
_spec = importlib.util.spec_from_file_location("lepulse_protocol", _PROTOCOL)
assert _spec and _spec.loader
protocol = importlib.util.module_from_spec(_spec)
sys.modules["lepulse_protocol"] = protocol
_spec.loader.exec_module(protocol)

FRAME_HANDLES = {"h=0x001d", "h=0x001f", "h=0x0022"}


def _rebuild_user_info(frame: bytes) -> bytes:
    user = protocol.ScaleUser(
        height_cm=frame[11],
        weight_kg=int.from_bytes(frame[12:14], "big") / 100 or None,
        male=bool(frame[14] & 0x80),
        age=frame[14] & 0x7F,
    )
    return protocol.build_user_info(
        frame[0],
        user,
        utc_timestamp=int.from_bytes(frame[4:8], "big"),
        utc_offset_minutes=int.from_bytes(frame[8:10], "big", signed=True),
        user_slot=frame[10],
        flags=frame[19] & protocol.FLAGS_MASK,
    )


def _rebuild_user_list(frame: bytes) -> bytes:
    users = []
    for index in range(frame[4]):
        entry = frame[5 + 4 * index : 9 + 4 * index]
        users.append(
            protocol.ScaleUser(
                height_cm=entry[0],
                weight_kg=int.from_bytes(entry[1:3], "big") / 100 or None,
                male=bool(entry[3] & 0x80),
                age=entry[3] & 0x7F,
            )
        )
    return protocol.build_user_list(frame[0], users, frame[19] & protocol.FLAGS_MASK)


def main() -> int:
    """Run the checks and return a process exit code."""
    parser = argparse.ArgumentParser()
    parser.add_argument("capture", type=Path)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    stats: Counter[str] = Counter()
    failures: list[str] = []
    for line in args.capture.read_text().splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[3] not in FRAME_HANDLES:
            continue
        frame = bytes.fromhex("".join(parts[4:]))
        if len(frame) != protocol.FRAME_LENGTH:
            continue  # CCCD writes
        stats["frames"] += 1
        if not protocol.is_valid(frame):
            failures.append(f"checksum: {frame.hex(' ')}")
            continue
        stats["checksum_ok"] += 1
        stats[f"type_{frame[3]:02x}"] += 1
        if frame[19] & protocol.FLAGS_MASK:
            stats["flags_set"] += 1
        if parts[1] == "WAAGE->APP":
            message = protocol.decode(frame)
            if args.verbose:
                print(parts[0], message)
        elif frame[3] == protocol.FrameType.ACK_TO_SCALE:
            if protocol.build_ack(frame[0], frame[4]) != frame:
                failures.append(f"ack rebuild: {frame.hex(' ')}")
            else:
                stats["ack_rebuilt"] += 1
        elif frame[3] == protocol.FrameType.USER_INFO:
            if _rebuild_user_info(frame) != frame:
                failures.append(f"B1 rebuild: {frame.hex(' ')}")
            else:
                stats["b1_rebuilt"] += 1
        elif frame[3] == protocol.FrameType.USER_LIST:
            if _rebuild_user_list(frame) != frame:
                failures.append(f"B2 rebuild: {frame.hex(' ')}")
            else:
                stats["b2_rebuilt"] += 1

    for key in sorted(stats):
        print(f"{key:14} {stats[key]}")
    for failure in failures:
        print("FAIL", failure if args.verbose else failure.split(":")[0])
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
