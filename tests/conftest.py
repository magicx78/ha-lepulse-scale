"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import patch

from bleak.backends.device import BLEDevice
from habluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lepulse_scale.const import (
    CONF_BIRTH_YEAR,
    CONF_HEIGHT,
    CONF_INITIAL_WEIGHT,
    CONF_SEND_USER_DATA,
    CONF_SEX,
    CONF_TOLERANCE,
    DOMAIN,
    MANUFACTURER_ID,
    SERVICE_UUID,
    SEX_FEMALE,
    SEX_MALE,
    SUBENTRY_TYPE_PERSON,
)

ADDRESS = "AA:BB:CC:DD:EE:FF"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom_components."""


@pytest.fixture
def skip_bluetooth(hass: HomeAssistant) -> None:
    """Pretend the bluetooth stack is set up (no adapters in CI)."""
    hass.config.components.update({"bluetooth", "bluetooth_adapters"})


def make_service_info(
    *, address: str = ADDRESS, name: str = "F4", uuids: list[str] | None = None
) -> BluetoothServiceInfoBleak:
    """Build an advertisement like the F4 sends (MAC reversed in manufacturer data)."""
    mac_reversed = bytes.fromhex(address.replace(":", ""))[::-1]
    return BluetoothServiceInfoBleak(
        name=name,
        address=address,
        rssi=-60,
        manufacturer_data={MANUFACTURER_ID: mac_reversed},
        service_data={},
        service_uuids=[SERVICE_UUID] if uuids is None else uuids,
        source="local",
        device=BLEDevice(address, name, None),
        advertisement=None,
        connectable=True,
        time=0.0,
        tx_power=None,
    )


def person(name: str, height: int, year: int, sex: str, weight: float) -> ConfigSubentryData:
    """Person subentry data."""
    return ConfigSubentryData(
        data={
            CONF_NAME: name,
            CONF_HEIGHT: height,
            CONF_BIRTH_YEAR: year,
            CONF_SEX: sex,
            CONF_INITIAL_WEIGHT: weight,
        },
        subentry_type=SUBENTRY_TYPE_PERSON,
        title=name,
        unique_id=None,
    )


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    """Config entry with the two persons of the household (90 kg / 60 kg)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Lescale F4 EEFF",
        unique_id=ADDRESS,
        data={CONF_ADDRESS: ADDRESS},
        options={CONF_TOLERANCE: 8.0, CONF_SEND_USER_DATA: True},
        subentries_data=[
            person("Alex", 185, 1980, SEX_MALE, 90.0),
            person("Sam", 165, 1985, SEX_FEMALE, 60.0),
        ],
    )


@pytest.fixture
def no_ble_start() -> Generator[None]:
    """Do not register bluetooth callbacks during setup tests."""
    with patch(
        "custom_components.lepulse_scale.coordinator.LepulseScaleCoordinator.async_start",
        return_value=lambda: None,
    ):
        yield
