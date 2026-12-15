"""Select platform for Hughes Power Watchdog integration."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    DOMAIN,
    REPORT_MODE_INSTANTANEOUS,
    REPORT_MODE_INTERVAL,
    SELECT_REPORT_MODE,
    SIGNAL_REPORT_MODE_CHANGED,
)
from .coordinator import HughesPowerWatchdogCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Hughes Power Watchdog select entities."""
    coordinator: HughesPowerWatchdogCoordinator = hass.data[DOMAIN][
        config_entry.entry_id
    ]
    async_add_entities([HughesPowerWatchdogReportModeSelect(coordinator)])


class HughesPowerWatchdogReportModeSelect(SelectEntity, RestoreEntity):
    """Choose whether sensors update on every report or at an interval."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:timer-cog-outline"
    _attr_translation_key = SELECT_REPORT_MODE
    _attr_options = [REPORT_MODE_INSTANTANEOUS, REPORT_MODE_INTERVAL]

    def __init__(self, coordinator: HughesPowerWatchdogCoordinator) -> None:
        """Initialize the select."""
        self._coordinator = coordinator
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_{SELECT_REPORT_MODE}"
        )
        self._attr_device_info = coordinator.device_info

    @property
    def current_option(self) -> str:
        """Return the active reporting mode."""
        return self._coordinator.report_mode

    async def async_added_to_hass(self) -> None:
        """Restore the last chosen mode."""
        await super().async_added_to_hass()
        state = await self.async_get_last_state()
        if state is not None and state.state in self._attr_options:
            self._coordinator.report_mode = state.state
            self._notify_mode_changed()

    async def async_select_option(self, option: str) -> None:
        """Set the reporting mode."""
        self._coordinator.report_mode = option
        self._notify_mode_changed()
        self.async_write_ha_state()

    def _notify_mode_changed(self) -> None:
        """Tell the interval number to update its availability."""
        async_dispatcher_send(
            self.hass,
            f"{SIGNAL_REPORT_MODE_CHANGED}_{self._coordinator.config_entry.entry_id}",
        )
