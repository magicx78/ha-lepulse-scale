"""Person assignment tests: household with ~90 kg and ~60 kg."""

from __future__ import annotations

from custom_components.lepulse_scale.matching import Candidate, match_person

TOL = 8.0


def household(alex: float | None = 90.0, sam: float | None = 60.0) -> list[Candidate]:
    return [Candidate("alex", alex), Candidate("sam", sam)]


def test_first_measurement_uses_profile_weight() -> None:
    assert match_person(91.3, household(), TOL) == "alex"
    assert match_person(58.7, household(), TOL) == "sam"


def test_closest_wins_without_asking() -> None:
    # Halfway-ish values still go to the closer person
    assert match_person(76.0, household(), 20.0) == "alex"
    assert match_person(74.0, household(), 20.0) == "sam"


def test_outside_every_tolerance_is_unassigned() -> None:
    assert match_person(75.0, household(), TOL) is None
    assert match_person(110.0, household(), TOL) is None
    assert match_person(40.0, household(), TOL) is None


def test_exact_tie_is_unassigned() -> None:
    assert match_person(75.0, household(), 20.0) is None


def test_drift_over_weeks_follows_reference() -> None:
    """Alex loses ~0.5 kg a week for 20 weeks; the reference follows."""
    reference = 90.0
    for week in range(20):
        weight = 90.0 - 0.5 * (week + 1)
        assert match_person(weight, household(alex=reference), TOL) == "alex"
        reference = weight
    assert reference == 80.0
    # Against the stale start weight 80 kg would be out of tolerance (10 kg off)
    assert match_person(80.0, household(alex=90.0), TOL) is None


def test_outlier_does_not_steal_assignment() -> None:
    # Someone holding a 10 kg box: 100 kg is still closest to Alex and within 10 kg
    assert match_person(100.0, household(), 10.0) == "alex"
    # With the default tolerance it stays unassigned and does not move the reference
    assert match_person(100.5, household(), TOL) is None


def test_single_person_bootstrap() -> None:
    assert match_person(70.0, [Candidate("only", None)], TOL) == "only"
    assert match_person(70.0, [Candidate("a", None), Candidate("b", None)], TOL) is None
    assert match_person(70.0, [], TOL) is None


def test_person_without_reference_is_skipped() -> None:
    assert match_person(61.0, household(alex=None), TOL) == "sam"
