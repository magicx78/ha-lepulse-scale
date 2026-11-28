"""Diagnostics with personal and health data redacted."""

from __future__ import annotations

from dataclasses import asdict
import logging
import time
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant

from .const import CONF_BIRTH_YEAR, CONF_HEIGHT, CONF_INITIAL_WEIGHT
from .coordinator import LepulseConfigEntry

_LOGGER = logging.getLogger(__name__)

TO_REDACT = {
    CONF_ADDRESS,
    CONF_NAME,
    CONF_BIRTH_YEAR,
    CONF_HEIGHT,
    CONF_INITIAL_WEIGHT,
    "title",
    "unique_id",
    "weight_kg",
    "impedance",
    "pulse",
    "bmi",
    "body",
    "live_weight_kg",
}


def _scanner_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Human-readable name of the scanner/proxy, if Home Assistant knows it."""
    if source is None:
        return None
    scanner = bluetooth.async_scanner_by_source(hass, source)
    return scanner.name if scanner else None


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LepulseConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": async_redact_data(
            {
                "title": entry.title,
                "unique_id": entry.unique_id,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            TO_REDACT,
        ),
        "persons": [
            async_redact_data({"subentry_id": sub.subentry_id, "data": dict(sub.data)}, TO_REDACT)
            for sub in entry.subentries.values()
        ],
        "measurements": async_redact_data(
            {pid: asdict(m) for pid, m in data.measurements.items()}, TO_REDACT
        ),
        "unassigned": async_redact_data(asdict(data.unassigned), TO_REDACT)
        if data.unassigned
        else None,
        "connected": data.connected,
        "last_session": data.last_session,
        "policy": coordinator.policy.as_dict(time.monotonic()),
        "last_rssi": coordinator.last_rssi,
        "last_source": coordinator.last_source,
        "last_scanner": _scanner_name(hass, coordinator.last_source),
        "device_info_frame": coordinator.device_info_raw.hex(" ")
        if coordinator.device_info_raw
        else None,
    }
