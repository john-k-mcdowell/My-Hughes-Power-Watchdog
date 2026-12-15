"""Tests for the instantaneous / interval reporting entities (issue #27)."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.components.number import NumberExtraStoredData
from homeassistant.core import State

from custom_components.hughes_power_watchdog.const import (
    REPORT_MODE_INSTANTANEOUS,
    REPORT_MODE_INTERVAL,
    SENSOR_VOLTAGE_L1,
)
from custom_components.hughes_power_watchdog.number import (
    HughesPowerWatchdogReportIntervalNumber,
)
from custom_components.hughes_power_watchdog.select import (
    HughesPowerWatchdogReportModeSelect,
)

from .packets import v1_packet

COORDINATOR = "custom_components.hughes_power_watchdog.coordinator"


def _feed(coordinator, **kwargs) -> None:
    """Deliver one Line 1 V1 packet as two BLE chunks."""
    packet = v1_packet(1, **kwargs)
    coordinator._notification_handler_v1(0, bytearray(packet[:20]))
    coordinator._notification_handler_v1(0, bytearray(packet[20:]))


def _setup(make_coordinator, interval: float | None):
    coordinator = make_coordinator()
    if interval is not None:
        coordinator.report_mode = REPORT_MODE_INTERVAL
        coordinator.report_interval = interval
    published: list[dict] = []
    coordinator.async_set_updated_data = published.append
    return coordinator, published


async def test_instantaneous_publishes_every_packet(make_coordinator) -> None:
    coordinator, published = _setup(make_coordinator, None)
    for _ in range(3):
        _feed(coordinator)
    assert len(published) == 3


async def test_interval_publishes_latest_sample_not_average(make_coordinator) -> None:
    coordinator, published = _setup(make_coordinator, 30)
    with patch(f"{COORDINATOR}.time.monotonic") as clock:
        clock.return_value = 1000.0
        _feed(coordinator, voltage=120.0)  # first packet publishes
        clock.return_value = 1010.0
        _feed(coordinator, voltage=118.0)  # throttled
        clock.return_value = 1029.0
        _feed(coordinator, voltage=122.0)  # throttled
        assert len(published) == 1
        clock.return_value = 1030.0
        _feed(coordinator, voltage=124.0)  # interval elapsed
    assert [d[SENSOR_VOLTAGE_L1] for d in published] == [120.0, 124.0]


async def test_error_change_bypasses_interval(make_coordinator) -> None:
    coordinator, published = _setup(make_coordinator, 3600)
    with patch(f"{COORDINATOR}.time.monotonic", return_value=1000.0):
        _feed(coordinator)
        _feed(coordinator)  # throttled
        assert len(published) == 1
        _feed(coordinator, error=8)  # error code changed
    assert len(published) == 2


async def test_control_state_change_bypasses_interval(make_coordinator) -> None:
    """Relay, neutral detection and backlight changes publish immediately."""
    coordinator, published = _setup(make_coordinator, 3600)
    with patch(f"{COORDINATOR}.time.monotonic", return_value=1000.0):
        _feed(coordinator)
        _feed(coordinator)  # throttled
        assert len(published) == 1
        for expected, (attr, value) in enumerate(
            (("_neutral_monitoring", 0), ("_backlight", 3)), start=2
        ):
            setattr(coordinator, attr, value)
            _feed(coordinator)
            assert len(published) == expected, attr
            _feed(coordinator)  # unchanged again: throttled
            assert len(published) == expected, attr


def _v2_error_packet(code: int) -> bytearray:
    """Return a V2 ErrorReport packet holding one ongoing error record."""
    record = bytearray(16)
    record[4:9] = bytes((26, 12, 15, 8, 30))  # start time
    record[9] = 0x55  # ongoing
    record[15] = code
    return bytearray(b"$yw@\x01\x01\x02\x00\x10" + record + b"q!")


async def test_repeated_v2_error_report_is_throttled(make_coordinator) -> None:
    """A WD_E7 sends the same ErrorReport after every data packet (issue #27)."""
    coordinator, published = _setup(make_coordinator, 30)
    with patch(f"{COORDINATOR}.time.monotonic", return_value=1000.0):
        coordinator._notification_handler_v2(0, _v2_error_packet(8))
        coordinator._notification_handler_v2(0, _v2_error_packet(8))
        coordinator._notification_handler_v2(0, _v2_error_packet(8))
        assert len(published) == 1
        coordinator._notification_handler_v2(0, _v2_error_packet(3))  # changed
    assert len(published) == 2


async def test_repeated_v1_error_record_is_throttled(make_coordinator) -> None:
    coordinator, published = _setup(make_coordinator, 30)
    record = bytearray(16)
    record[0:2] = b"Er"
    record[9] = 0x55
    record[15] = 8
    with patch(f"{COORDINATOR}.time.monotonic", return_value=1000.0):
        coordinator._notification_handler_v1(0, bytearray(record))
        coordinator._notification_handler_v1(0, bytearray(record))
        assert len(published) == 1
        record[15] = 3  # same record id, new content
        coordinator._notification_handler_v1(0, bytearray(record))
    assert len(published) == 2


async def test_command_reply_bypasses_interval(make_coordinator) -> None:
    coordinator, published = _setup(make_coordinator, 3600)
    with patch(f"{COORDINATOR}.time.monotonic", return_value=1000.0):
        _feed(coordinator)
        coordinator._notification_handler_v1(0, bytearray(b"relay on"))
    assert len(published) == 2


async def test_connection_check_does_not_publish_fresh_data(make_coordinator) -> None:
    coordinator, _ = _setup(make_coordinator, 3600)
    coordinator.data = {"cached": 1}
    coordinator._monitoring_enabled = True
    with patch.object(coordinator, "_request_device_status"):
        assert await coordinator._async_update_data() == {"cached": 1}


async def test_defaults_to_instantaneous(make_coordinator) -> None:
    coordinator = make_coordinator()
    assert coordinator.report_mode == REPORT_MODE_INSTANTANEOUS
    assert coordinator.report_interval == 30


async def test_select_sets_and_restores_mode(make_coordinator) -> None:
    coordinator = make_coordinator()
    select = HughesPowerWatchdogReportModeSelect(coordinator)
    select.hass = coordinator.hass
    assert select.current_option == REPORT_MODE_INSTANTANEOUS
    assert select.options == [REPORT_MODE_INSTANTANEOUS, REPORT_MODE_INTERVAL]

    with patch.object(select, "async_write_ha_state"):
        await select.async_select_option(REPORT_MODE_INTERVAL)
    assert coordinator.report_mode == REPORT_MODE_INTERVAL

    # Restore: a saved valid value is applied, junk is ignored
    other = make_coordinator()
    restored = HughesPowerWatchdogReportModeSelect(other)
    restored.hass = other.hass
    for saved, expected in (("interval", "interval"), ("bogus", "instantaneous")):
        other.report_mode = REPORT_MODE_INSTANTANEOUS
        with patch.object(
            restored, "async_get_last_state", return_value=State("select.x", saved)
        ):
            await restored.async_added_to_hass()
        assert other.report_mode == expected


async def test_number_sets_and_restores_interval(make_coordinator) -> None:
    coordinator = make_coordinator()
    number = HughesPowerWatchdogReportIntervalNumber(coordinator)
    number.hass = coordinator.hass
    assert number.native_value == 30
    assert (number.native_min_value, number.native_max_value) == (1, 3600)

    with patch.object(number, "async_write_ha_state"):
        await number.async_set_native_value(120)
    assert coordinator.report_interval == 120

    def stored(value):
        return NumberExtraStoredData(3600, 1, 1, "s", value)

    for saved, expected in ((45.0, 45.0), (0, 45.0), (3601, 45.0), (None, 45.0)):
        with patch.object(
            number, "async_get_last_number_data", return_value=stored(saved)
        ):
            await number.async_added_to_hass()
        assert coordinator.report_interval == expected, saved


async def test_interval_number_unavailable_in_instantaneous_mode(
    make_coordinator,
) -> None:
    """The interval can't be edited while it would have no effect."""
    coordinator = make_coordinator()
    number = HughesPowerWatchdogReportIntervalNumber(coordinator)
    select = HughesPowerWatchdogReportModeSelect(coordinator)
    select.hass = number.hass = coordinator.hass
    assert not number.available

    with patch.object(select, "async_write_ha_state"):
        await select.async_select_option(REPORT_MODE_INTERVAL)
    assert number.available

    with patch.object(select, "async_write_ha_state"):
        await select.async_select_option(REPORT_MODE_INSTANTANEOUS)
    assert not number.available


async def test_mode_change_refreshes_number_state(make_coordinator) -> None:
    """Changing the mode signals the number so its availability is rewritten."""
    coordinator = make_coordinator()
    number = HughesPowerWatchdogReportIntervalNumber(coordinator)
    select = HughesPowerWatchdogReportModeSelect(coordinator)
    select.hass = number.hass = coordinator.hass
    with (
        patch.object(number, "async_write_ha_state") as number_write,
        patch.object(number, "async_get_last_number_data", return_value=None),
        patch.object(select, "async_write_ha_state"),
    ):
        await number.async_added_to_hass()
        await select.async_select_option(REPORT_MODE_INTERVAL)
        await coordinator.hass.async_block_till_done()
    number_write.assert_called()
