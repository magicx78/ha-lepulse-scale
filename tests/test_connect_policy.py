"""Connection heuristic tests."""

from __future__ import annotations

import pytest

from custom_components.lepulse_scale.connect_policy import ConnectPolicy, connect_attempts


def make() -> ConnectPolicy:
    return ConnectPolicy(
        min_interval=30, max_interval=600, wake_gap=30, min_spacing=10, cooldown=120
    )


def test_first_advertisement_connects() -> None:
    policy = make()
    policy.note_advertisement(0)
    assert policy.should_connect(0)


def test_no_parallel_sessions() -> None:
    policy = make()
    policy.session_started(0)
    assert not policy.should_connect(1)


def test_periodic_probe_with_backoff() -> None:
    policy = make()
    policy.session_started(0)
    policy.session_finished(20, saw_weight=False, got_result=False)
    assert policy.interval == 60
    for t in range(21, 80, 5):  # keeps advertising without a gap: no wake-up
        policy.note_advertisement(t)
        assert not policy.should_connect(t)
    policy.note_advertisement(80)
    assert policy.should_connect(80)
    for _ in range(10):
        policy.session_finished(0, saw_weight=False, got_result=False)
    assert policy.interval == 600


def test_wake_after_silence_connects_early() -> None:
    policy = make()
    policy.note_advertisement(0)
    policy.session_started(0)
    policy.session_finished(20, saw_weight=False, got_result=False)
    policy.note_advertisement(22)  # continuous advertising: no wake
    assert not policy.should_connect(25)
    policy.note_unavailable()
    policy.note_advertisement(40)  # back after being gone -> wake
    assert policy.should_connect(40)


def test_wake_respects_min_spacing() -> None:
    policy = make()
    policy.session_started(100)
    policy.session_finished(103, saw_weight=False, got_result=False)
    policy.note_unavailable()
    policy.note_advertisement(105)
    assert not policy.should_connect(105)
    assert policy.should_connect(113)


def test_cooldown_holds_periodic_probes() -> None:
    policy = make()
    policy.session_started(0)
    policy.session_finished(30, saw_weight=True, got_result=True)
    for t in range(35, 150, 5):  # advertising without a gap: no wake-up
        policy.note_advertisement(t)
        assert not policy.should_connect(t)
    assert policy.interval == 30
    policy.note_advertisement(150)
    assert policy.should_connect(150)


def test_wake_overrides_cooldown_after_min_spacing() -> None:
    policy = make()
    policy.session_started(0)
    policy.session_finished(30, saw_weight=True, got_result=True)
    policy.note_advertisement(35)  # inside the burst that just ended: not a wake-up
    assert not policy.should_connect(35)
    policy.note_advertisement(70)  # silent for 35 s, then a new burst
    assert policy.should_connect(70)


def test_wake_inside_cooldown_waits_for_min_spacing() -> None:
    policy = make()
    policy.session_started(0)
    policy.session_finished(100, saw_weight=True, got_result=True)
    policy.note_unavailable()
    policy.note_advertisement(103)
    assert not policy.should_connect(103)
    policy.note_advertisement(110)
    assert policy.should_connect(110)


def test_no_probe_while_scale_is_silent() -> None:
    policy = make()
    policy.note_advertisement(0)
    policy.session_started(0)
    policy.session_finished(5, saw_weight=False, got_result=False)
    assert not policy.should_connect(16)  # last packet 16 s ago
    assert not policy.should_connect(1000)  # long past the interval, still silent


def test_probe_allowed_while_advertising() -> None:
    policy = make()
    policy.note_advertisement(0)
    policy.session_started(0)
    policy.session_finished(5, saw_weight=False, got_result=False)
    for t in range(10, 40, 5):
        policy.note_advertisement(t)
    assert policy.should_connect(40) is False  # interval 60 from the end at 5
    for t in range(40, 66, 5):
        policy.note_advertisement(t)
    assert policy.should_connect(65)


def test_never_heard_never_connects() -> None:
    assert not make().should_connect(1000)


def test_wake_after_burst_gap_resets_long_interval() -> None:
    policy = make()
    policy.note_advertisement(0)
    policy.interval = 600
    policy.session_started(0)
    policy.session_finished(10, saw_weight=False, got_result=False)
    assert policy.interval == 600
    policy.note_advertisement(105)  # new burst after a long silence
    assert policy.interval == 30
    assert policy.should_connect(105)


@pytest.mark.parametrize("kind", ["asleep", "skipped"])
def test_asleep_and_skipped_sessions_keep_the_interval(kind: str) -> None:
    policy = make()
    policy.interval = 240
    policy.session_started(0)
    policy.session_finished(20, saw_weight=False, got_result=False, **{kind: True})
    assert policy.interval == 240
    assert policy.last_attempt == 20
    assert not policy.in_progress
    assert policy.as_dict()[f"{kind}_sessions"] == 1


def test_burst_packets_after_a_session_do_not_wake_again() -> None:
    policy = make()
    policy.note_advertisement(0)
    policy.session_started(0)
    policy.session_finished(40, saw_weight=False, got_result=False)  # long connect
    for t in (41, 44, 48, 52):  # rest of the burst
        policy.note_advertisement(t)
    assert not policy.should_connect(52)  # interval 60 not over, no wake-up


def test_as_dict_reports_age_of_last_packet() -> None:
    policy = make()
    assert policy.as_dict(10)["last_seen"] is None
    policy.note_advertisement(4)
    assert policy.as_dict(10)["last_seen"] == 6


def test_no_wake_right_after_long_session() -> None:
    policy = make()
    policy.note_advertisement(0)
    policy.session_started(0)
    policy.session_finished(90, saw_weight=True, got_result=False)
    for t in range(91, 121, 5):  # adverts resume after disconnect, no gap
        policy.note_advertisement(t)
        assert not policy.should_connect(t)
    policy.note_advertisement(121)
    assert policy.should_connect(121)  # regular probe interval


def test_invisible_scale_never_connects() -> None:
    policy = make()
    assert not policy.should_connect(1000, visible=False)
    assert policy.as_dict()["in_progress"] is False


@pytest.mark.parametrize(
    ("paths", "attempts"),
    [(0, 4), (1, 4), (2, 6), (3, 8), (4, 8), (10, 8)],
)
def test_connect_attempts_grow_with_paths(paths: int, attempts: int) -> None:
    assert connect_attempts(paths) == attempts
