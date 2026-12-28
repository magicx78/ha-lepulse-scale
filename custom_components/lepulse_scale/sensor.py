"""Sensors for the Lepulse scale: per person and for the scale itself."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
import logging
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfMass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SUBENTRY_TYPE_PERSON
from .coordinator import LepulseConfigEntry, LepulseScaleCoordinator, Measurement, PersonProfile
from .entity import LepulsePersonEntity, LepulseScaleEntity

_LOGGER = logging.getLogger(__name__)

UNIT_OHM = "Ω"
UNIT_BPM = "bpm"
UNIT_BMI = "kg/m²"
UNIT_KCAL = "kcal"

PARALLEL_UPDATES = 0

BODY_KEYS = frozenset(
    {"body_fat", "fat_free_mass", "body_water", "skeletal_muscle_mass", "bone_mass", "bmr"}
)


def _body(key: str) -> Callable[[Measurement], float | None]:
    def _value(measurement: Measurement) -> float | None:
        return measurement.body.get(key) if measurement.body else None

    return _value


@dataclass(frozen=True, kw_only=True)
class LepulsePersonSensorDescription(SensorEntityDescription):
    """Describes a per-person sensor."""

    value_fn: Callable[[Measurement], float | int | datetime | None]


PERSON_SENSORS: tuple[LepulsePersonSensorDescription, ...] = (
    LepulsePersonSensorDescription(
        key="weight",
        translation_key="weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda m: m.weight_kg,
    ),
    LepulsePersonSensorDescription(
        key="impedance",
        translation_key="impedance",
        native_unit_of_measurement=UNIT_OHM,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda m: m.impedance,
    ),
    LepulsePersonSensorDescription(
        key="pulse",
        translation_key="pulse",
        native_unit_of_measurement=UNIT_BPM,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda m: m.pulse,
    ),
    LepulsePersonSensorDescription(
        key="bmi",
        translation_key="bmi",
        native_unit_of_measurement=UNIT_BMI,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda m: m.bmi,
    ),
    LepulsePersonSensorDescription(
        key="body_fat",
        translation_key="body_fat",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_body("body_fat_percent"),
    ),
    LepulsePersonSensorDescription(
        key="fat_free_mass",
        translation_key="fat_free_mass",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_body("fat_free_mass_kg"),
    ),
    LepulsePersonSensorDescription(
        key="body_water",
        translation_key="body_water",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_body("body_water_percent"),
    ),
    LepulsePersonSensorDescription(
        key="skeletal_muscle_mass",
        translation_key="skeletal_muscle_mass",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_body("skeletal_muscle_mass_kg"),
    ),
    LepulsePersonSensorDescription(
        key="bone_mass",
        translation_key="bone_mass",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_body("bone_mass_kg"),
    ),
    LepulsePersonSensorDescription(
        key="bmr",
        translation_key="bmr",
        native_unit_of_measurement=UNIT_KCAL,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_body("bmr_kcal"),
    ),
    LepulsePersonSensorDescription(
        key="last_measurement",
        translation_key="last_measurement",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda m: m.measured_at,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LepulseConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create scale sensors and one set of sensors per person subentry."""
    coordinator = entry.runtime_data
    async_add_entities([LiveWeightSensor(coordinator), UnassignedWeightSensor(coordinator)])
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_TYPE_PERSON:
            continue
        person = coordinator.profile(subentry_id)
        if person is None:
            continue
        async_add_entities(
            [LepulsePersonSensor(coordinator, person, desc) for desc in PERSON_SENSORS],
            config_subentry_id=subentry_id,
        )


class LepulsePersonSensor(LepulsePersonEntity, RestoreSensor):
    """A value of the latest measurement assigned to one person."""

    entity_description: LepulsePersonSensorDescription

    def __init__(
        self,
        coordinator: LepulseScaleCoordinator,
        person: PersonProfile,
        description: LepulsePersonSensorDescription,
    ) -> None:
        """Bind description and person."""
        super().__init__(coordinator, person, description.key)
        self.entity_description = description
        self._update_from_coordinator()

    @property
    def _measurement(self) -> Measurement | None:
        return self.coordinator.data.measurements.get(self.person.person_id)

    def _update_from_coordinator(self) -> bool:
        """Copy the value from the coordinator; False if it has none."""
        measurement = self._measurement
        if measurement is None:
            return False
        self._attr_native_value = self.entity_description.value_fn(measurement)
        return True

    async def async_added_to_hass(self) -> None:
        """Restore the last value if no stored measurement is available."""
        await super().async_added_to_hass()
        if self._measurement is None and (last := await self.async_get_last_sensor_data()):
            self._attr_native_value = last.native_value

    @callback
    def _handle_coordinator_update(self) -> None:
        if self._update_from_coordinator():
            super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """Measurements stay valid while the scale sleeps."""
        return True

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """History flag on weight; impedance measurement time on body values."""
        if (m := self._measurement) is None:
            return None
        if self.entity_description.key == "weight":
            return {"from_scale_memory": m.history}
        if self.entity_description.key in BODY_KEYS and m.body_timestamp is not None:
            return {"body_measured_at": datetime.fromtimestamp(m.body_timestamp, UTC).isoformat()}
        return None


class LiveWeightSensor(LepulseScaleEntity, SensorEntity):
    """Live weight while somebody stands on the scale (None otherwise)."""

    _attr_translation_key = "live_weight"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: LepulseScaleCoordinator) -> None:
        """Attach to the scale device."""
        super().__init__(coordinator, "live_weight")

    @property
    def available(self) -> bool:
        """Always available; None when no session is running."""
        return True

    @property
    def native_value(self) -> float | None:
        """Current live weight."""
        return self.coordinator.data.live_weight_kg

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Connection state of the session."""
        return {
            "connected": self.coordinator.data.connected,
            "state": self.coordinator.data.live_state,
        }


class UnassignedWeightSensor(LepulseScaleEntity, RestoreSensor):
    """Last weigh-in that could not be assigned to any person."""

    _attr_translation_key = "unassigned_weight"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: LepulseScaleCoordinator) -> None:
        """Attach to the scale device."""
        super().__init__(coordinator, "unassigned_weight")
        self._restored: float | None = None

    async def async_added_to_hass(self) -> None:
        """Restore the last value if the store has none."""
        await super().async_added_to_hass()
        if self.coordinator.data.unassigned is None and (
            last := await self.async_get_last_sensor_data()
        ):
            value = last.native_value
            self._restored = float(value) if isinstance(value, (int, float)) else None

    @property
    def available(self) -> bool:
        """Always available."""
        return True

    @property
    def native_value(self) -> float | None:
        """Weight of the unassigned measurement."""
        if (m := self.coordinator.data.unassigned) is None:
            return self._restored
        return m.weight_kg

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Impedance, pulse and time of the unassigned measurement."""
        if (m := self.coordinator.data.unassigned) is None:
            return None
        return {
            "impedance": m.impedance,
            "pulse": m.pulse,
            "measured_at": m.measured_at.isoformat(),
            "from_scale_memory": m.history,
        }
