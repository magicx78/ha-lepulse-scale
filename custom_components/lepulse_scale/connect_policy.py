"""Decide when to open a GATT connection to the scale.

Pure module without Home Assistant imports; all times are monotonic seconds.

The F4 advertises only in short bursts (about 13 s, packets 0.2-4.3 s apart)
while it is awake, i.e. when somebody presses or steps on it, and accepts
connections only around such a burst. Then it stays silent. Home Assistant does
not forward repeated identical advertisements to callbacks, so the coordinator
polls the time of the last packet and feeds it in here. The policy combines:

1. Presence: never start a session unless a packet was heard within
   ``adv_fresh`` seconds. A connect to a sleeping scale only fails.
2. Wake-up: a packet after at least ``wake_gap`` seconds of silence (or the
   first one ever) means a new burst. Connect right away (respecting
   ``min_spacing`` between attempts, and even during the cooldown) and reset
   ``interval`` to ``min_interval``.
3. Periodic probe: while the scale keeps advertising, connect at most every
   ``interval`` seconds. The interval doubles after every idle or failed session
   and resets to ``min_interval`` once a session saw weight.
4. Cooldown: after a completed weigh-in, periodic probes wait ``cooldown``
   seconds (the person is still stepping off). A real wake-up overrides this.

A connect that failed right away (the burst lasts about 13 s) is retried after
``burst_retry_spacing`` seconds, at most ``burst_retries`` times per wake-up and
only while the scale is still fresh; retries do not double the interval again.

Sessions are started by wake-ups; the periodic probe rarely applies, because
the scale is silent between bursts and a probe needs a fresh packet. A session
skipped because no connection path existed says nothing about the scale and
leaves ``interval`` unchanged.

Known limits: a new weigh-in is only seen as a wake-up after at least
``wake_gap`` seconds of silence since the previous session ended; an earlier one
is picked up by the next connection as a history record. Weigh-ins missed in
between are not lost: the scale stores them and replays them as history records
on the next connection.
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
    adv_fresh: float = 15.0
    burst_retry_spacing: float = 3.0
    burst_retries: int = 3
    interval: float = field(init=False)
    in_progress: bool = field(default=False, init=False)
    last_advertisement: float | None = field(default=None, init=False)
    last_seen: float | None = field(default=None, init=False)
    skipped_sessions: int = field(default=0, init=False)
    retries_done: int = field(default=0, init=False)
    in_retry: bool = field(default=False, init=False)
    _retry_open: bool = field(default=False, init=False)
    last_attempt: float | None = field(default=None, init=False)
    last_measurement: float | None = field(default=None, init=False)
    _pending_wake: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        """Start with the shortest probe interval."""
        self.interval = self.min_interval

    def note_advertisement(self, now: float) -> None:
        """Record an advertisement; a wake-up after a silent period resets the interval."""
        if self.last_advertisement is None or now - self.last_advertisement >= self.wake_gap:
            self._pending_wake = True
            self.interval = self.min_interval
            self.retries_done = 0
        self.last_advertisement = (
            now if self.last_advertisement is None else max(self.last_advertisement, now)
        )
        self.last_seen = now if self.last_seen is None else max(self.last_seen, now)

    def note_unavailable(self) -> None:
        """Forget the last advertisement; the next one counts as a wake-up."""
        self.last_advertisement = None

    def should_connect(self, now: float, *, visible: bool = True) -> bool:
        """Return True if a connection attempt should start now."""
        if self.in_progress or not visible:
            return False
        if self.last_seen is None or now - self.last_seen > self.adv_fresh:
            return False  # the scale sleeps; a connect would only fail
        since_attempt = None if self.last_attempt is None else now - self.last_attempt
        spaced = since_attempt is None or since_attempt >= self.min_spacing
        if self._pending_wake and spaced:
            return True  # a real wake-up overrides the cooldown
        if (
            self._retry_open
            and self.retries_done < self.burst_retries
            and since_attempt is not None
            and since_attempt >= self.burst_retry_spacing
        ):
            return True  # the last connect failed inside this burst; also during the cooldown
        if self.last_measurement is not None and now - self.last_measurement < self.cooldown:
            return False
        return since_attempt is None or since_attempt >= self.interval

    def session_started(self, now: float) -> None:
        """Mark a connection attempt as running."""
        self.in_progress = True
        self.last_attempt = now
        self.in_retry = self._retry_open and not self._pending_wake
        if self.in_retry:
            self.retries_done += 1
        self._retry_open = False
        self._pending_wake = False

    def session_finished(
        self,
        now: float,
        *,
        saw_weight: bool,
        got_result: bool,
        skipped: bool = False,
        connect_failed: bool = False,
    ) -> None:
        """Update backoff state after a session (successful or not).

        ``skipped`` (no connection path) is not an outcome of the scale: it leaves
        ``interval`` alone. ``connect_failed`` (never connected) opens a retry inside
        the burst; a retry does not double the interval again.
        """
        self.in_progress = False
        # The scale does not advertise while connected; without this the first
        # advertisement after a long session would look like a wake-up.
        self.last_advertisement = now
        self._pending_wake = False
        # Probe interval and spacing count from the end of the last session
        self.last_attempt = now
        if got_result:
            self.last_measurement = now
        self.skipped_sessions += skipped
        if skipped:
            self._retry_open = False
            return
        self._retry_open = connect_failed
        if not connect_failed:
            self.retries_done = 0  # the session connected
        elif self.in_retry:
            return
        if saw_weight or got_result:
            self.interval = self.min_interval
        else:
            self.interval = min(self.interval * 2, self.max_interval)

    def as_dict(self, now: float | None = None) -> dict[str, float | bool | int | None]:
        """Return the state for diagnostics; ``now`` turns ``last_seen`` into an age."""
        age = None if now is None or self.last_seen is None else round(now - self.last_seen, 1)
        return {
            "interval": self.interval,
            "in_progress": self.in_progress,
            "last_advertisement": self.last_advertisement,
            "last_seen": age,
            "last_attempt": self.last_attempt,
            "last_measurement": self.last_measurement,
            "skipped_sessions": self.skipped_sessions,
            "burst_retries_done": self.retries_done,
        }
