"""Number platform for Hughes Power Watchdog integration."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    MAX_REPORT_INTERVAL,
    MIN_REPORT_INTERVAL,
    NUMBER_REPORT_INTERVAL,
    REPORT_MODE_INTERVAL,
    SIGNAL_REPORT_MODE_CHANGED,
)
from .coordinator import HughesPowerWatchdogCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hughes Power Watchdog number entities."""
    coordinator: HughesPowerWatchdogCoordinator = hass.data[DOMAIN][
        config_entry.entry_id
    ]
    async_add_entities([HughesPowerWatchdogReportIntervalNumber(coordinator)])


class HughesPowerWatchdogReportIntervalNumber(RestoreNumber):
    """Seconds between sensor updates when the reporting mode is Interval.

    Unavailable while the mode is Instantaneous, since the value is unused.
    """

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:timer-outline"
    _attr_translation_key = NUMBER_REPORT_INTERVAL
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = MIN_REPORT_INTERVAL
    _attr_native_max_value = MAX_REPORT_INTERVAL
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS

    def __init__(self, coordinator: HughesPowerWatchdogCoordinator) -> None:
        """Initialize the number."""
        self._coordinator = coordinator
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_{NUMBER_REPORT_INTERVAL}"
        )
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        """Only usable in Interval mode."""
        return self._coordinator.report_mode == REPORT_MODE_INTERVAL

    @property
    def native_value(self) -> float:
        """Return the report interval in seconds."""
        return self._coordinator.report_interval

    async def async_added_to_hass(self) -> None:
        """Restore the last chosen interval."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_REPORT_MODE_CHANGED}_{self._coordinator.config_entry.entry_id}",
                self.async_write_ha_state,
            )
        )
        # RestoreNumber keeps the value even while the entity is unavailable
        data = await self.async_get_last_number_data()
        value = data.native_value if data else None
        if value is not None and MIN_REPORT_INTERVAL <= value <= MAX_REPORT_INTERVAL:
            self._coordinator.report_interval = float(value)

    async def async_set_native_value(self, value: float) -> None:
        """Set the report interval."""
        self._coordinator.report_interval = value
        self.async_write_ha_state()
