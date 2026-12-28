"""The Lepulse Lescale F4 Bluetooth scale integration."""

from __future__ import annotations

import logging

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import LepulseConfigEntry, LepulseScaleCoordinator, measurement_store

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: LepulseConfigEntry) -> bool:
    """Set up the scale from a config entry."""
    coordinator = LepulseScaleCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(coordinator.async_start())
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_update))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LepulseConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: LepulseConfigEntry) -> None:
    """Delete the stored measurements together with the entry (health data)."""
    await measurement_store(hass, entry.entry_id).async_remove()


async def _async_reload_on_update(hass: HomeAssistant, entry: LepulseConfigEntry) -> None:
    """Reload after options or person subentries changed."""
    hass.config_entries.async_schedule_reload(entry.entry_id)
