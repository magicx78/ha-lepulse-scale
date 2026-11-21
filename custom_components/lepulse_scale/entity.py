"""Base entities for the Lepulse scale."""

from __future__ import annotations

import logging

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import LepulseScaleCoordinator, PersonProfile

_LOGGER = logging.getLogger(__name__)


class LepulseScaleEntity(CoordinatorEntity[LepulseScaleCoordinator]):
    """Entity on the scale device itself."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LepulseScaleCoordinator, key: str) -> None:
        """Attach to the scale device."""
        super().__init__(coordinator)
        address = coordinator.address
        self._attr_unique_id = f"{address}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=coordinator.config_entry.title,
        )


class LepulsePersonEntity(CoordinatorEntity[LepulseScaleCoordinator]):
    """Entity on a person device (one device per person subentry)."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: LepulseScaleCoordinator, person: PersonProfile, key: str
    ) -> None:
        """Attach to the person's device."""
        super().__init__(coordinator)
        self.person = person
        self._attr_unique_id = f"{coordinator.address}_{person.person_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{coordinator.address}_{person.person_id}")},
            manufacturer=MANUFACTURER,
            model="Person profile",
            name=person.name,
        )
