"""Body composition estimates from weight, height, age, sex and impedance.

Pure module without Home Assistant imports.

All equations are published, peer-reviewed formulas. They were developed for
hand-to-foot tetrapolar BIA at 50 kHz; the F4 measures foot-to-foot, so every
value here is an approximation and will differ from the vendor app (which uses
an undisclosed algorithm).

Sources:
* Sun SS, Chumlea WC, Heymsfield SB, et al. "Development of bioelectrical
  impedance analysis prediction equations for body composition with the use of
  a multicomponent model for use in epidemiologic surveys."
  Am J Clin Nutr 2003;77:331-340. -> total body water (TBW), fat-free mass (FFM)
* Janssen I, Heymsfield SB, Baumgartner RN, Ross R. "Estimation of skeletal
  muscle mass by bioelectrical impedance analysis."
  J Appl Physiol 2000;89:465-471. -> skeletal muscle mass (SMM)
* Katch-McArdle equation, BMR = 370 + 21.6 * FFM (McArdle WD, Katch FI,
  Katch VL. Exercise Physiology, Lippincott Williams & Wilkins). -> BMR
* Bone mass: no validated public BIA equation exists. We use 5 % of FFM, the
  order of magnitude of total body mineral in multicomponent body composition
  models (Wang ZM, Pierson RN, Heymsfield SB, "The five-level model",
  Am J Clin Nutr 1992;56:19-28). Treat it as a rough estimate only.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging

_LOGGER = logging.getLogger(__name__)

BONE_FRACTION_OF_FFM = 0.05
MIN_AGE = 10
MAX_AGE = 100


@dataclass(frozen=True, slots=True)
class BodyComposition:
    """Estimated body composition values."""

    body_fat_percent: float
    fat_free_mass_kg: float
    body_water_percent: float
    skeletal_muscle_mass_kg: float
    bone_mass_kg: float
    bmr_kcal: float


def bmi(weight_kg: float, height_cm: float) -> float | None:
    """Return the body mass index, or None for invalid input."""
    if weight_kg <= 0 or height_cm <= 0:
        return None
    height_m = height_cm / 100
    return round(weight_kg / (height_m * height_m), 1)


def estimate(
    *,
    weight_kg: float,
    height_cm: float,
    age: int,
    male: bool,
    impedance_ohm: float,
    impedance_min: float = 200,
    impedance_max: float = 1200,
) -> BodyComposition | None:
    """Estimate body composition; returns None if the input is implausible."""
    if weight_kg <= 0 or height_cm <= 0:
        return None
    if not impedance_min <= impedance_ohm <= impedance_max:
        return None
    if not MIN_AGE <= age <= MAX_AGE:
        return None

    h2_r = height_cm * height_cm / impedance_ohm  # height^2 / resistance, cm^2/ohm

    # Sun et al. 2003
    if male:
        tbw = 1.203 + 0.449 * h2_r + 0.176 * weight_kg
        ffm = -10.678 + 0.652 * h2_r + 0.262 * weight_kg + 0.015 * impedance_ohm
    else:
        tbw = 3.747 + 0.450 * h2_r + 0.113 * weight_kg
        ffm = -9.529 + 0.696 * h2_r + 0.168 * weight_kg + 0.016 * impedance_ohm

    # Keep the derived values physically meaningful
    ffm = max(min(ffm, weight_kg), 0.0)
    tbw = max(min(tbw, ffm), 0.0)

    # Janssen et al. 2000 (sex: 1 male, 0 female)
    smm = 0.401 * h2_r + 3.825 * (1 if male else 0) - 0.071 * age + 5.102
    smm = max(min(smm, ffm), 0.0)

    fat_percent = (weight_kg - ffm) / weight_kg * 100
    return BodyComposition(
        body_fat_percent=round(fat_percent, 1),
        fat_free_mass_kg=round(ffm, 1),
        body_water_percent=round(tbw / weight_kg * 100, 1),
        skeletal_muscle_mass_kg=round(smm, 1),
        bone_mass_kg=round(ffm * BONE_FRACTION_OF_FFM, 1),
        bmr_kcal=round(370 + 21.6 * ffm),
    )
