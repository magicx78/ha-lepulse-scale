"""Connection paths (Bluetooth adapters and proxies) that can reach the scale.

Pure module without Home Assistant imports. It reads the scanners habluetooth
hands out through duck typing and never trusts the optional methods: an old
habluetooth without them, or a scanner returning nothing, only leaves the
diagnostics fields empty.

Home Assistant picks the proxy for every connect attempt itself (best signal,
minus a penalty per earlier failure of that proxy); an integration cannot pin
one. What it can see is which proxies are candidates and how often each failed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import logging
from typing import Any

from bleak_retry_connector import NO_RSSI_VALUE

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ConnectPath:
    """One connectable scanner that heard the scale."""

    source: str
    name: str
    rssi: int | None
    failures: int | None  # failed connects to the scale counted by the scanner, if known
    slots: int | None  # connection slots in total, if the scanner reports them
    free: int | None
    scanner: Any = field(repr=False, compare=False, default=None)

    @property
    def usable(self) -> bool:
        """False if the scanner reports slots and none of them is free."""
        return not (self.slots and self.free == 0)

    def as_dict(self) -> dict[str, Any]:
        """Return the path for diagnostics."""
        return {
            "source": self.source,
            "name": self.name,
            "rssi": self.rssi,
            "failures": self.failures,
            "slots": self.slots,
            "free": self.free,
        }


def _optional_call(scanner: Any, method: str, *args: Any) -> Any:
    """Call an optional scanner method; None if it is missing or fails."""
    func = getattr(scanner, method, None)
    if not callable(func):
        return None
    try:
        return func(*args)
    except Exception:
        _LOGGER.debug("Scanner %s: %s() failed", getattr(scanner, "source", "?"), method)
        return None


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def read_failures(scanner: Any, address: str) -> int | None:
    """Return the scanner's failed connects to the address, None if unknown."""
    return _int_or_none(_optional_call(scanner, "connection_failures", address))


def path_from_device(device: Any, address: str) -> ConnectPath:
    """Build a path from a habluetooth ``BluetoothScannerDevice``."""
    scanner = device.scanner
    allocations = _optional_call(scanner, "get_allocations")
    return ConnectPath(
        source=scanner.source,
        name=getattr(scanner, "name", None) or scanner.source,
        rssi=_int_or_none(getattr(device.advertisement, "rssi", None)),
        failures=read_failures(scanner, address),
        slots=_int_or_none(getattr(allocations, "slots", None)),
        free=_int_or_none(getattr(allocations, "free", None)),
        scanner=scanner,
    )


def usable_paths(devices: Iterable[Any], address: str) -> list[ConnectPath]:
    """Return the paths worth connecting through, strongest signal first."""
    paths = [path_from_device(device, address) for device in devices]
    return sorted((p for p in paths if p.usable), key=_signal, reverse=True)


def _signal(path: ConnectPath) -> int:
    return NO_RSSI_VALUE if path.rssi is None else path.rssi


def best_path(paths: list[ConnectPath]) -> ConnectPath | None:
    """Return the path with the strongest signal."""
    return max(paths, key=_signal, default=None)


def failed_paths(paths: list[ConnectPath], address: str) -> dict[str, int]:
    """Return new failed connects per source since the paths were built.

    Counts only grow while a proxy keeps failing; the proxy that finally connects
    gets its counter cleared, so its earlier failures in this session are not seen.
    """
    failed: dict[str, int] = {}
    for path in paths:
        after = read_failures(path.scanner, address)
        if path.failures is not None and after is not None and after > path.failures:
            failed[path.source] = after - path.failures
    return failed


def connected_path(paths: list[ConnectPath], address: str) -> ConnectPath | None:
    """Return the path whose scanner holds a connection to the address."""
    for path in paths:
        allocations = _optional_call(path.scanner, "get_allocations")
        allocated = getattr(allocations, "allocated", None)
        if isinstance(allocated, list | tuple | set) and address.upper() in (
            str(item).upper() for item in allocated
        ):
            return path
    return None


def describe(paths: list[ConnectPath], failed: dict[str, int]) -> str:
    """Return a one-line summary such as ``ks (-67 dBm, +3 failed), wave (-85 dBm)``."""
    parts = []
    for path in paths:
        details = [f"{path.rssi} dBm" if path.rssi is not None else "no signal"]
        if count := failed.get(path.source):
            details.append(f"+{count} failed")
        parts.append(f"{path.name} ({', '.join(details)})")
    return ", ".join(parts)
