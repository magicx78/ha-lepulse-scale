"""Test helpers of whichever Home Assistant pytest plugin is installed."""

try:
    from pytest_homeassistant.common import MockConfigEntry
except ImportError:  # Python 3.13 / Home Assistant 2026.2
    from pytest_homeassistant_custom_component.common import MockConfigEntry

__all__ = ["MockConfigEntry"]
