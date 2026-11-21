"""Assign a weigh-in to a person by closeness to their reference weight.

Pure module without Home Assistant imports.

The reference weight of a person is their last assigned measurement, or the
approximate weight from the profile until the first one exists. Because the
reference moves with every weigh-in, slow drift over weeks is followed
automatically.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import logging

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Candidate:
    """A person with the reference weight used for matching."""

    person_id: str
    reference_kg: float | None


def match_person(
    weight_kg: float,
    candidates: Iterable[Candidate],
    tolerance_kg: float,
) -> str | None:
    """Return the id of the person this weight belongs to, or None.

    Rules:
    * The person with the smallest distance to their reference weight wins,
      without asking.
    * ``tolerance_kg`` is only a safety net: if even the closest person is
      further away, the weigh-in stays unassigned.
    * An exact tie between two persons stays unassigned.
    * If nobody has a reference weight and exactly one person exists, that
      person gets the weigh-in (single-person bootstrap).
    """
    people = list(candidates)
    if not people:
        return None
    scored = sorted(
        (abs(weight_kg - p.reference_kg), p.person_id) for p in people if p.reference_kg is not None
    )
    if not scored:
        return people[0].person_id if len(people) == 1 else None
    best_distance, best_id = scored[0]
    if best_distance > tolerance_kg:
        _LOGGER.debug("%.2f kg is outside the tolerance of every person", weight_kg)
        return None
    if len(scored) > 1 and scored[1][0] == best_distance:
        _LOGGER.debug("Tie for %.2f kg between %s", weight_kg, scored[:2])
        return None
    return best_id
