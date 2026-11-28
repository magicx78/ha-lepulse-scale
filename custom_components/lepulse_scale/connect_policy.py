"""Decide when to open a GATT connection to the scale.

Pure module without Home Assistant imports; all times are monotonic seconds.

The F4 keeps advertising while idle, so "advertisement seen" alone is not a
reason to connect. The policy combines three signals:

1. Wake-up: an advertisement after the scale was silent for ``wake_gap``
   seconds (or the first one ever) means somebody probably just stepped on it.
   Connect right away (respecting ``min_spacing`` between attempts).
2. Periodic probe: while the scale stays visible, connect at most every
   ``interval`` seconds. The interval doubles after every idle session (no
   weight on the scale, or connection failure) up to ``max_interval`` and
   resets to ``min_interval`` once a session saw weight.
3. Cooldown: after a completed weigh-in, do not connect again for
   ``cooldown`` seconds (the person is still stepping off).

Weigh-ins missed in between are not lost: the scale stores them and replays
them as history records on the next connection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from .const import CONNECT_ATTEMPTS, CONNECT_ATTEMPTS_MAX, CONNECT_ATTEMPTS_PER_EXTRA_PATH

_LOGGER = logging.getLogger(__name__)


def connect_attempts(paths: int) -> int:
    """Return how many connect attempts to allow with this many usable proxies."""
    extra_paths = max(paths, 1) - 1
    return min(
        CONNECT_ATTEMPTS + extra_paths * CONNECT_ATTEMPTS_PER_EXTRA_PATH, CONNECT_ATTEMPTS_MAX
    )


@dataclass(slots=True)
class ConnectPolicy:
    """Stateful connection heuristic."""

    min_interval: float = 30.0
    max_interval: float = 600.0
    wake_gap: float = 30.0
    min_spacing: float = 10.0
    cooldown: float = 120.0
    interval: float = field(init=False)
    in_progress: bool = field(default=False, init=False)
    last_advertisement: float | None = field(default=None, init=False)
    last_attempt: float | None = field(default=None, init=False)
    last_measurement: float | None = field(default=None, init=False)
    _pending_wake: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        """Start with the shortest probe interval."""
        self.interval = self.min_interval

    def note_advertisement(self, now: float) -> None:
        """Record an advertisement; flags a wake-up after a silent period."""
        if self.last_advertisement is None or now - self.last_advertisement >= self.wake_gap:
            self._pending_wake = True
        self.last_advertisement = now

    def note_unavailable(self) -> None:
        """Forget the last advertisement; the next one counts as a wake-up."""
        self.last_advertisement = None

    def should_connect(self, now: float, *, visible: bool = True) -> bool:
        """Return True if a connection attempt should start now."""
        if self.in_progress or not visible:
            return False
        if self.last_measurement is not None and now - self.last_measurement < self.cooldown:
            self._pending_wake = False
            return False
        since_attempt = None if self.last_attempt is None else now - self.last_attempt
        if self._pending_wake and (since_attempt is None or since_attempt >= self.min_spacing):
            return True
        return since_attempt is None or since_attempt >= self.interval

    def session_started(self, now: float) -> None:
        """Mark a connection attempt as running."""
        self.in_progress = True
        self.last_attempt = now
        self._pending_wake = False

    def session_finished(self, now: float, *, saw_weight: bool, got_result: bool) -> None:
        """Update backoff state after a session (successful or not)."""
        self.in_progress = False
        # The scale does not advertise while connected; without this the first
        # advertisement after a long session would look like a wake-up.
        self.last_advertisement = now
        self._pending_wake = False
        # Probe interval and spacing count from the end of the last session
        self.last_attempt = now
        if got_result:
            self.last_measurement = now
        if saw_weight or got_result:
            self.interval = self.min_interval
        else:
            self.interval = min(self.interval * 2, self.max_interval)

    def as_dict(self) -> dict[str, float | bool | None]:
        """Return the state for diagnostics."""
        return {
            "interval": self.interval,
            "in_progress": self.in_progress,
            "last_advertisement": self.last_advertisement,
            "last_attempt": self.last_attempt,
            "last_measurement": self.last_measurement,
        }
