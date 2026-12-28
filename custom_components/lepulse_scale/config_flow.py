"""Config flow: Bluetooth discovery, options and person subentries."""

from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Any

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
import voluptuous as vol

from .const import (
    CONF_BIRTH_YEAR,
    CONF_HEIGHT,
    CONF_INITIAL_WEIGHT,
    CONF_SEND_USER_DATA,
    CONF_SEX,
    CONF_TOLERANCE,
    DEFAULT_SEND_USER_DATA,
    DEFAULT_TOLERANCE_KG,
    DOMAIN,
    MANUFACTURER_ID,
    MAX_TOLERANCE_KG,
    MIN_TOLERANCE_KG,
    SERVICE_UUID,
    SEX_FEMALE,
    SEX_MALE,
    SUBENTRY_TYPE_PERSON,
)

_LOGGER = logging.getLogger(__name__)


def is_supported(info: BluetoothServiceInfoBleak) -> bool:
    """Return True if the advertisement looks like an F4 scale."""
    if MANUFACTURER_ID not in info.manufacturer_data:
        return False
    # The service UUID may only be in the scan response (passive scanners)
    return SERVICE_UUID in info.service_uuids or info.name == "F4"


def _title(info: BluetoothServiceInfoBleak) -> str:
    return f"Lescale {info.name or 'F4'} {info.address[-5:].replace(':', '')}"


class LepulseScaleConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a scale from Bluetooth discovery or manual selection."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        self._discovery: BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a discovered scale."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        if not is_supported(discovery_info):
            return self.async_abort(reason="not_supported")
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"name": _title(discovery_info)}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user to confirm the discovered scale."""
        assert self._discovery is not None
        if user_input is not None:
            return self._create(self._discovery)
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": _title(self._discovery)},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user pick one of the scales currently in range."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self._create(self._discovered[address])

        current = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            if info.address in current or info.address in self._discovered:
                continue
            if is_supported(info):
                self._discovered[info.address] = info
        if not self._discovered:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {
                            address: f"{_title(info)} ({address})"
                            for address, info in self._discovered.items()
                        }
                    )
                }
            ),
        )

    def _create(self, info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        return self.async_create_entry(
            title=_title(info),
            data={CONF_ADDRESS: info.address},
            options={
                CONF_TOLERANCE: DEFAULT_TOLERANCE_KG,
                CONF_SEND_USER_DATA: DEFAULT_SEND_USER_DATA,
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LepulseOptionsFlow:
        """Return the options flow."""
        return LepulseOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Persons are managed as subentries."""
        return {SUBENTRY_TYPE_PERSON: PersonSubentryFlow}


class LepulseOptionsFlow(OptionsFlow):
    """Matching tolerance and user-data handshake.

    The entry's update listener reloads the integration, so this is a plain
    OptionsFlow (combining a listener with OptionsFlowWithReload is
    deprecated).
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options form."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_TOLERANCE,
                    default=options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE_KG),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_TOLERANCE_KG,
                        max=MAX_TOLERANCE_KG,
                        step=0.1,
                        unit_of_measurement="kg",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_SEND_USER_DATA,
                    default=options.get(CONF_SEND_USER_DATA, DEFAULT_SEND_USER_DATA),
                ): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)


def _person_schema(defaults: dict[str, Any]) -> vol.Schema:
    year = datetime.now(UTC).year
    initial = defaults.get(CONF_INITIAL_WEIGHT)
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, "")): TextSelector(),
            vol.Required(CONF_HEIGHT, default=defaults.get(CONF_HEIGHT, 170)): NumberSelector(
                NumberSelectorConfig(
                    min=100,
                    max=250,
                    step=1,
                    unit_of_measurement="cm",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_BIRTH_YEAR, default=defaults.get(CONF_BIRTH_YEAR, year - 40)
            ): NumberSelector(
                NumberSelectorConfig(
                    min=year - 100, max=year - 10, step=1, mode=NumberSelectorMode.BOX
                )
            ),
            vol.Required(CONF_SEX, default=defaults.get(CONF_SEX, SEX_MALE)): SelectSelector(
                SelectSelectorConfig(
                    options=[SEX_MALE, SEX_FEMALE],
                    translation_key=CONF_SEX,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Required(
                CONF_INITIAL_WEIGHT,
                description={"suggested_value": initial} if initial else None,
            ): NumberSelector(
                NumberSelectorConfig(
                    min=10,
                    max=250,
                    step=0.1,
                    unit_of_measurement="kg",
                    mode=NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _clean_person(user_input: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = {
        CONF_NAME: str(user_input[CONF_NAME]).strip(),
        CONF_HEIGHT: int(user_input[CONF_HEIGHT]),
        CONF_BIRTH_YEAR: int(user_input[CONF_BIRTH_YEAR]),
        CONF_SEX: user_input[CONF_SEX],
    }
    if user_input.get(CONF_INITIAL_WEIGHT):
        data[CONF_INITIAL_WEIGHT] = round(float(user_input[CONF_INITIAL_WEIGHT]), 2)
    return data


class PersonSubentryFlow(ConfigSubentryFlow):
    """Add or edit a person profile."""

    def _name_taken(self, name: str, *, ignore: str | None = None) -> bool:
        """Return True if another person of this scale has the name."""
        return any(
            sub.subentry_id != ignore and sub.data.get(CONF_NAME, "").casefold() == name.casefold()
            for sub in self._get_entry().subentries.values()
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Create a person."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean_person(user_input)
            if not data[CONF_NAME]:
                errors[CONF_NAME] = "name_required"
            elif self._name_taken(data[CONF_NAME]):
                errors[CONF_NAME] = "name_exists"
            else:
                return self.async_create_entry(title=data[CONF_NAME], data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=_person_schema(user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Edit an existing person."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean_person(user_input)
            if not data[CONF_NAME]:
                errors[CONF_NAME] = "name_required"
            elif self._name_taken(data[CONF_NAME], ignore=subentry.subentry_id):
                errors[CONF_NAME] = "name_exists"
            else:
                return self.async_update_and_abort(
                    self._get_entry(), subentry, title=data[CONF_NAME], data=data
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_person_schema(user_input or dict(subentry.data)),
            errors=errors,
        )
