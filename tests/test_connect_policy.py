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
    policy.note_advertisement(21)
    assert not policy.should_connect(30)
    assert not policy.should_connect(79)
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


def test_cooldown_after_measurement() -> None:
    policy = make()
    policy.session_started(0)
    policy.session_finished(30, saw_weight=True, got_result=True)
    policy.note_unavailable()
    policy.note_advertisement(60)
    assert not policy.should_connect(60)
    assert not policy.should_connect(149)
    assert policy.should_connect(151)
    assert policy.interval == 30


def test_no_wake_right_after_long_session() -> None:
    policy = make()
    policy.note_advertisement(0)
    policy.session_started(0)
    policy.session_finished(90, saw_weight=True, got_result=False)
    policy.note_advertisement(91)  # adverts resume after disconnect
    assert not policy.should_connect(91)
    assert policy.should_connect(120)  # regular probe interval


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
