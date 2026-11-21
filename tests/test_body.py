"""Body composition formula tests (reference values computed by hand)."""

from __future__ import annotations

import pytest

from custom_components.lepulse_scale import body


def test_bmi() -> None:
    assert body.bmi(90, 185) == pytest.approx(26.3)
    assert body.bmi(60, 165) == pytest.approx(22.0)
    assert body.bmi(0, 180) is None
    assert body.bmi(80, 0) is None


def test_male_reference_values() -> None:
    # H^2/R = 185^2 / 480 = 71.302
    result = body.estimate(weight_kg=90, height_cm=185, age=45, male=True, impedance_ohm=480)
    assert result is not None
    # Sun 2003 male FFM: -10.678 + 0.652*71.302 + 0.262*90 + 0.015*480 = 66.589
    assert result.fat_free_mass_kg == pytest.approx(66.6, abs=0.05)
    assert result.body_fat_percent == pytest.approx(26.0, abs=0.1)
    # TBW: 1.203 + 0.449*71.302 + 0.176*90 = 49.059 -> 54.5 %
    assert result.body_water_percent == pytest.approx(54.5, abs=0.1)
    # Janssen 2000: 0.401*71.302 + 3.825 - 0.071*45 + 5.102 = 34.324
    assert result.skeletal_muscle_mass_kg == pytest.approx(34.3, abs=0.05)
    assert result.bone_mass_kg == pytest.approx(3.3, abs=0.05)
    # Katch-McArdle: 370 + 21.6*66.589 = 1808
    assert result.bmr_kcal == pytest.approx(1808, abs=1)


def test_female_reference_values() -> None:
    # H^2/R = 165^2 / 560 = 48.616
    result = body.estimate(weight_kg=60, height_cm=165, age=40, male=False, impedance_ohm=560)
    assert result is not None
    # FFM: -9.529 + 0.696*48.616 + 0.168*60 + 0.016*560 = 43.348
    assert result.fat_free_mass_kg == pytest.approx(43.3, abs=0.05)
    assert result.body_fat_percent == pytest.approx(27.8, abs=0.1)
    # TBW: 3.747 + 0.450*48.616 + 0.113*60 = 32.404 -> 54.0 %
    assert result.body_water_percent == pytest.approx(54.0, abs=0.1)
    # SMM: 0.401*48.616 - 0.071*40 + 5.102 = 21.757
    assert result.skeletal_muscle_mass_kg == pytest.approx(21.8, abs=0.05)


@pytest.mark.parametrize(
    ("kwargs"),
    [
        {"impedance_ohm": 50},
        {"impedance_ohm": 5000},
        {"age": 5},
        {"weight_kg": 0},
        {"height_cm": 0},
    ],
)
def test_implausible_input(kwargs: dict) -> None:
    base = {"weight_kg": 80, "height_cm": 180, "age": 40, "male": True, "impedance_ohm": 500}
    base.update(kwargs)
    assert body.estimate(**base) is None


def test_values_are_clamped() -> None:
    # Very low impedance for a light person would give FFM > weight without clamping
    result = body.estimate(weight_kg=25, height_cm=200, age=30, male=True, impedance_ohm=200)
    assert result is not None
    assert result.fat_free_mass_kg <= 25
    assert result.body_fat_percent >= 0
