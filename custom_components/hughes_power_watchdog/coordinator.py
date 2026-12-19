"""Data coordinator for Hughes Power Watchdog integration."""

from __future__ import annotations

import asyncio
import logging
import struct
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    # V1 protocol constants
    BYTE_CURRENT_END,
    BYTE_CURRENT_START,
    BYTE_ENERGY_END,
    BYTE_ENERGY_START,
    BYTE_ERROR_CODE,
    BYTE_HEADER_END,
    BYTE_HEADER_START,
    BYTE_LINE_ID_END,
    BYTE_LINE_ID_START,
    BYTE_POWER_END,
    BYTE_POWER_START,
    BYTE_VOLTAGE_END,
    BYTE_VOLTAGE_START,
    CHARACTERISTIC_UUID_TX,
    CHUNK_SIZE,
    HEADER_BYTES,
    LINE_1_ID,
    LINE_2_ID,
    TOTAL_DATA_SIZE,
    V1_BYTE_FREQUENCY_START,
    V1_BYTE_POWER_FACTOR_END,
    V1_BYTE_POWER_FACTOR_START,
    V1_POWER_FACTOR_DIVISOR,
    V1_BYTE_FREQUENCY_END,
    V1_CHARACTERISTIC_UUID_CMD,
    V1_CHARACTERISTIC_UUID_RX,
    V1_BACKLIGHT_PAYLOAD_PREFIX,
    V1_CMD_DELETE_ALL_RECORDS,
    V1_CMD_RELAY_ON,
    V1_CMD_SET_TIME,
    V1_ENERGY_RESET_PAYLOAD,
    V1_COMMAND_REPLY_PREFIXES,
    V1_TRIP_LATCH_SECONDS,
    V1_TRIP_RESTART_ERROR_CODES,
    V1_TRIP_RESTART_PAYLOAD,
    V1_TRIP_RESTART_REPLY,
    # V2 protocol constants
    DEVICE_NAME_PREFIXES_V2,
    V2_SERVICE_UUID,
    V2_BYTE_BACKLIGHT,
    V2_BYTE_CURRENT_END,
    V2_BYTE_CURRENT_START,
    V2_BYTE_ENERGY_END,
    V2_BYTE_ENERGY_START,
    V2_BYTE_MSG_TYPE,
    V2_BYTE_POWER_END,
    V2_BYTE_POWER_START,
    V2_BYTE_VOLTAGE_END,
    V2_BYTE_VOLTAGE_START,
    V2_BYTE_OUTPUT_VOLTAGE_START,
    V2_BYTE_OUTPUT_VOLTAGE_END,
    V2_BYTE_NEUTRAL_MONITORING,
    V2_BYTE_BOOST_MODE,
    V2_BYTE_TEMPERATURE,
    V2_BYTE_FREQUENCY_START,
    V2_BYTE_FREQUENCY_END,
    V2_BYTE_ERROR_CODE,
    V2_BYTE_LINE_ID,
    V2_BYTE_POWER_FACTOR_START,
    V2_BYTE_POWER_FACTOR_END,
    V2_CHARACTERISTIC_UUID,
    V2_CMD_ENERGY_RESET,
    V2_CMD_ERROR_DEL,
    V2_CMD_NEUTRAL_DETECTION,
    V2_CMD_SET_BACKLIGHT,
    V2_CMD_SET_OPEN,
    V2_CMD_SET_TIME,
    V2_END_MARKER,
    V2_HEADER,
    V2_INIT_COMMAND,
    V2_MIN_DATA_PACKET_SIZE,
    V2_MIN_ENERGY_PACKET_SIZE,
    V2_MIN_EXTENDED_PACKET_SIZE,
    V2_MSG_TYPE_DATA,
    V2_MSG_TYPE_ERROR,
    V2_NEUTRAL_DISABLE,
    V2_NEUTRAL_ENABLE,
    V2_PROTOCOL_VERSION,
    V2_RELAY_OFF,
    V2_RELAY_ON,
    V2_RESULT_SUCCESS,
    V2_SEQUENCE_MAX,
    V2_VOLTAGE_MAX,
    V2_VOLTAGE_MIN,
    # V2 dual-block constants
    V2_DUAL_BLOCK_L2_VOLTAGE_START,
    V2_DUAL_BLOCK_L2_VOLTAGE_END,
    V2_DUAL_BLOCK_L2_CURRENT_START,
    V2_DUAL_BLOCK_L2_CURRENT_END,
    V2_DUAL_BLOCK_L2_POWER_START,
    V2_DUAL_BLOCK_L2_POWER_END,
    V2_DUAL_BLOCK_L2_ENERGY_START,
    V2_DUAL_BLOCK_L2_ENERGY_END,
    V2_DUAL_BLOCK_L2_OUTPUT_VOLTAGE_START,
    V2_DUAL_BLOCK_L2_OUTPUT_VOLTAGE_END,
    V2_DUAL_BLOCK_L2_NEUTRAL_MONITORING,
    V2_DUAL_BLOCK_L2_BOOST_MODE,
    V2_DUAL_BLOCK_L2_TEMPERATURE,
    V2_DUAL_BLOCK_L2_FREQUENCY_START,
    V2_DUAL_BLOCK_L2_FREQUENCY_END,
    V2_DUAL_BLOCK_L2_ERROR_CODE,
    V2_DUAL_BLOCK_L2_LINE_ID,
    V2_DUAL_BLOCK_L2_POWER_FACTOR_START,
    V2_DUAL_BLOCK_L2_POWER_FACTOR_END,
    V2_DUAL_BLOCK_RELAY_OPEN_BIT,
    V2_DUAL_BLOCK_TRIP_ERROR_CODES,
    # V1 protocol UUIDs
    LEGACY_SERVICE_UUID,
    # Shared constants
    CONF_DUAL_LINE,
    CONNECTION_CHECK_INTERVAL,
    DEFAULT_REPORT_INTERVAL,
    DEFAULT_REPORT_MODE,
    REPORT_MODE_INTERVAL,
    CONNECTION_DELAY_REDUCTION,
    CONNECTION_MAX_ATTEMPTS,
    CONNECTION_MAX_DELAY,
    DATA_COLLECTION_TIMEOUT,
    DISCONNECT_TIMEOUT,
    DATA_CONVERSION_FACTOR,
    FREQUENCY_CONVERSION_FACTOR,
    DOMAIN,
    NOTIFICATION_STALE_TIMEOUT,
    SENSOR_BACKLIGHT,
    SENSOR_COMBINED_POWER,
    SENSOR_CURRENT_L1,
    SENSOR_CURRENT_L2,
    SENSOR_ENERGY_L1,
    SENSOR_ENERGY_L2,
    SENSOR_ERROR_CODE,
    SENSOR_ERROR_TEXT,
    SENSOR_POWER_L1,
    SENSOR_POWER_L2,
    SENSOR_TOTAL_POWER,
    SENSOR_VOLTAGE_L1,
    SENSOR_VOLTAGE_L2,
    SENSOR_FREQUENCY,
    SENSOR_FREQUENCY_L2,
    SENSOR_OUTPUT_VOLTAGE,
    SENSOR_TEMPERATURE,
    SENSOR_RELAY_STATUS,
    SENSOR_BOOST_MODE,
    SENSOR_NEUTRAL_DETECTION,
    SENSOR_NEUTRAL_MONITORING_ENABLED,
    SENSOR_POWER_FACTOR,
    SENSOR_POWER_FACTOR_L2,
    V1_BACKLIGHT_MAX,
    V2_BACKLIGHT_MAX,
    ERROR_CODES,
)

_LOGGER = logging.getLogger(__name__)



class HughesPowerWatchdogCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Class to manage Hughes Power Watchdog data via BLE.

    Both V1 and V2 devices stream data continuously via BLE
    notifications. The coordinator subscribes once and pushes updates
    to entities in real-time. The update_interval acts as a connection
    watchdog, reconnecting if the subscription drops.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize the coordinator."""
        self.address: str = config_entry.data["address"]
        self.device_name: str = config_entry.title
        self.config_entry = config_entry

        # Whether the device has a second line (50A). It's only known once
        # Line 2 data arrives, so it's remembered across restarts.
        self._is_dual_line: bool = config_entry.data.get(CONF_DUAL_LINE, False)

        # Protocol detection - initially based on device name, confirmed by service discovery
        self._is_v2_protocol: bool | None = None
        self._protocol_detected_by_service: bool = False

        # Initial guess based on device name
        if self._detect_v2_by_name(self.device_name):
            self._is_v2_protocol = True
            _LOGGER.info(
                "[%s] Detected V2 protocol for device %s (by name prefix)",
                self.device_name,
                self.address,
            )
        else:
            self._is_v2_protocol = False
            _LOGGER.info(
                "[%s] Detected V1 protocol for device %s (by name prefix)",
                self.device_name,
                self.address,
            )

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.address}",
            update_interval=timedelta(seconds=CONNECTION_CHECK_INTERVAL),
            config_entry=config_entry,
        )

        # Data buffers
        self._data_buffer: bytearray = bytearray()
        self._line_1_data: dict[str, float] = {}
        self._line_2_data: dict[str, float] = {}
        # Last known Line 2 energy, kept when a packet lacks valid Line 2 data
        self._line_2_energy: float | None = None
        self._error_code: int = 0
        self._frequency: float | None = None
        self._frequency_l2: float | None = None
        self._output_voltage: float | None = None
        self._temperature: int | None = None
        self._relay_status: int | None = None
        self._boost_mode: int | None = None
        self._neutral_monitoring: int | None = None
        self._power_factor: float | None = None
        self._power_factor_l2: float | None = None

        # V2 specific: track if initialization command has been sent
        self._v2_initialized: bool = False

        # V2 command sequence number (cycles 1-100)
        self._sequence_number: int = 0

        # Error record log (populated by V1/V2 error packet parsers)
        self._errors: list[dict[str, Any]] = []

        # V2 command acknowledgment tracking
        self._pending_ack: asyncio.Future | None = None
        self._pending_ack_cmd: int | None = None

        # Clock sync tracking (auto-sync once per connection session)
        self._time_synced: bool = False

        # V1 restart-after-trip tracking (last command sent, last ASCII reply)
        self._last_trip_restart_sent: float | None = None
        # Last V1 command written to 0xFFF5, as (description, timestamp)
        self._last_v1_command: tuple[str, float] | None = None
        # Last trip error (E3/E4/E8) seen on any V1 packet, as (code, timestamp)
        self._trip_latch: tuple[int, float] | None = None
        self._last_command_reply: str | None = None
        self._last_command_reply_time: float | None = None

        # Backlight level (read from V2 data stream, or last-set value for V1)
        self._backlight: int | None = None

        # Persistent subscription tracking (both protocols use push model)
        self._v1_notifications_active: bool = False
        self._v2_notifications_active: bool = False
        self._notification_count: int = 0
        self._last_notification_time: float = 0

        # Connection management
        self._client: BleakClient | None = None
        self._connection_lock = asyncio.Lock()
        self._last_activity_time: float = 0

        # Command queue for future two-way communication
        self._command_queue: asyncio.Queue = asyncio.Queue()
        self._command_worker_task: asyncio.Task | None = None
        self._health_monitor_task: asyncio.Task | None = None

        # Adaptive retry delays
        self._connect_delay: float = 0.0
        self._read_delay: float = 0.0

        # Monitoring state (for entity availability)
        self._monitoring_enabled: bool = True

        # Publish throttling (set by the select/number entities): in interval
        # mode routine data goes out every report_interval seconds; errors,
        # relay changes and command replies always go out immediately.
        self.report_mode: str = DEFAULT_REPORT_MODE
        self.report_interval: float = DEFAULT_REPORT_INTERVAL
        self._last_publish_time: float = 0.0
        self._last_published_status: tuple | None = None

        # Start background tasks
        self._start_background_tasks()

    @staticmethod
    def _detect_v2_by_name(device_name: str) -> bool:
        """Detect if device uses V2 protocol based on name.

        Args:
            device_name: The device name from Bluetooth advertisement.

        Returns:
            True if device name suggests V2 protocol, False otherwise.
        """
        matched = None
        for prefix in DEVICE_NAME_PREFIXES_V2:
            if device_name.startswith(prefix):
                matched = prefix
                break
        if matched:
            _LOGGER.debug(
                "Device name '%s' matched V2 prefix '%s'",
                device_name,
                matched,
            )
        return matched is not None

    async def _detect_protocol_by_service(self, client: BleakClient) -> bool:
        """Detect protocol by probing BLE service UUIDs on the connected device.

        Args:
            client: Connected BleakClient instance.

        Returns:
            True if V2 protocol detected, False for V1.
        """
        try:
            services = client.services
            service_uuids = [str(s.uuid).lower() for s in services]
            _LOGGER.debug(
                "[%s] Available services: %s", self.device_name, service_uuids
            )

            if V2_SERVICE_UUID.lower() in service_uuids:
                _LOGGER.info(
                    "[%s] Confirmed V2 protocol by service UUID",
                    self.device_name,
                )
                return True

            if LEGACY_SERVICE_UUID.lower() in service_uuids:
                _LOGGER.info(
                    "[%s] Confirmed V1 protocol by service UUID",
                    self.device_name,
                )
                return False

            _LOGGER.warning(
                "[%s] Could not detect protocol by service, "
                "using name-based detection",
                self.device_name,
            )
            return self._detect_v2_by_name(self.device_name)
        except Exception as err:
            _LOGGER.warning(
                "[%s] Error detecting protocol by service: %s",
                self.device_name,
                err,
            )
            return self._detect_v2_by_name(self.device_name)

    def _start_background_tasks(self) -> None:
        """Start background worker tasks."""
        if self._command_worker_task is None or self._command_worker_task.done():
            self._command_worker_task = asyncio.create_task(self._process_commands())
            _LOGGER.debug("Started command worker task for %s", self.address)

        if self._health_monitor_task is None or self._health_monitor_task.done():
            self._health_monitor_task = asyncio.create_task(
                self._monitor_connection_health()
            )
            _LOGGER.debug("Started connection health monitor for %s", self.address)

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information for the Hughes Power Watchdog."""
        model = "Power Watchdog V2" if self._is_v2_protocol else "Power Watchdog"
        return DeviceInfo(
            identifiers={(DOMAIN, self.address)},
            name=self.device_name,
            manufacturer="Hughes Autoformers",
            model=model,
            connections={(dr.CONNECTION_BLUETOOTH, self.address)},
        )

    @property
    def monitoring_enabled(self) -> bool:
        """Return True if monitoring is enabled."""
        return self._monitoring_enabled

    @property
    def is_v2_protocol(self) -> bool:
        """Return True if device uses the V2 protocol."""
        return self._is_v2_protocol

    @property
    def error_code(self) -> int:
        """Return the last error code reported by the device."""
        return self._error_code

    @property
    def v1_command_info(self) -> dict[str, Any]:
        """Return the last V1 command written and the device's last ASCII reply.

        Times are Unix timestamps (seconds), or None if not yet seen.
        """
        command, sent = self._last_v1_command or (None, None)
        return {
            "last_command": command,
            "last_command_sent": sent,
            "last_reply": self._last_command_reply,
            "last_reply_time": self._last_command_reply_time,
        }

    @property
    def active_trip_code(self) -> int | None:
        """Return the V1 trip error (3, 4 or 8) seen within the latch window.

        50A devices report errors per line packet, so the stored error code
        can flip between packets. This holds a trip for V1_TRIP_LATCH_SECONDS.
        """
        if self._trip_latch is None:
            return None
        code, seen = self._trip_latch
        if time.time() - seen > V1_TRIP_LATCH_SECONDS:
            return None
        return code

    @property
    def trip_restart_info(self) -> dict[str, Any]:
        """Return the last V1 restart-after-trip command and device reply.

        Times are Unix timestamps (seconds), or None if not yet seen.
        """
        return {
            "last_sent": self._last_trip_restart_sent,
            "last_reply": self._last_command_reply,
            "last_reply_time": self._last_command_reply_time,
        }

    @property
    def is_dual_line(self) -> bool:
        """Return True if device reports dual-line (50A) data."""
        return self._is_dual_line

    def _set_dual_line(self) -> None:
        """Remember that the device has a second line (50A)."""
        if self._is_dual_line:
            return
        self._is_dual_line = True
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={**self.config_entry.data, CONF_DUAL_LINE: True},
        )

    @property
    def has_booster(self) -> bool:
        """Return True if device reports real output voltage.

        Only V8/V9/E8/E9 Gen 2 models populate the output voltage field
        with actual regulated voltage. On V5/E5/V6/E6 models, the field
        mirrors the energy counter and must be suppressed.
        """
        if not self._is_v2_protocol or not self.device_name:
            return False
        name = self.device_name
        if name.startswith("WD_"):
            parts = name.split("_")
            if len(parts) >= 2:
                device_type = parts[1]  # e.g. "V5", "E5", "V8", "E9"
                return len(device_type) == 2 and device_type[1] in ("8", "9")
        return False

    async def _ensure_connected(self) -> BleakClient:
        """Ensure we have an active BLE connection.

        Uses connection lock to prevent multiple simultaneous connection attempts.
        Implements adaptive retry with exponential backoff on failures.

        Returns:
            BleakClient: Connected BLE client.

        Raises:
            UpdateFailed: If connection cannot be established after max attempts.
        """
        async with self._connection_lock:
            # Return existing connection if still valid
            if self._client and self._client.is_connected:
                return self._client

            # Get BLE device from Home Assistant's bluetooth component
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )

            if not ble_device:
                raise UpdateFailed(
                    f"Could not find Hughes Power Watchdog device {self.address}"
                )

            # Try to establish connection with retry logic
            last_error: Exception | None = None
            for attempt in range(CONNECTION_MAX_ATTEMPTS):
                try:
                    _LOGGER.debug(
                        "Attempting connection to %s (attempt %d/%d)",
                        self.address,
                        attempt + 1,
                        CONNECTION_MAX_ATTEMPTS,
                    )

                    # Create and connect client using establish_connection
                    self._client = await establish_connection(
                        BleakClient, ble_device, self.address
                    )
                    # A new connection has no init or subscriptions yet,
                    # even if the previous one was dropped by the device
                    # rather than closed through _disconnect().
                    self._reset_session_state()

                    # Success - reduce delay for next time
                    self._connect_delay = max(
                        self._connect_delay * CONNECTION_DELAY_REDUCTION, 0
                    )
                    self._last_activity_time = time.time()

                    _LOGGER.debug("Successfully connected to %s", self.address)
                    return self._client

                except BleakError as err:
                    last_error = err
                    _LOGGER.debug(
                        "Connection attempt %d failed: %s",
                        attempt + 1,
                        err,
                    )

                    # Increase delay for next attempt (exponential backoff)
                    if self._connect_delay == 0:
                        self._connect_delay = 1.0
                    else:
                        self._connect_delay = min(
                            self._connect_delay * 2, CONNECTION_MAX_DELAY
                        )

                    # Wait before retry (unless it's the last attempt)
                    if attempt < CONNECTION_MAX_ATTEMPTS - 1:
                        await asyncio.sleep(self._connect_delay)

            # All attempts failed
            raise UpdateFailed(
                f"Failed to connect to {self.address} after {CONNECTION_MAX_ATTEMPTS} attempts: {last_error}"
            )

    async def _disconnect(self, client: BleakClient | None = None) -> None:
        """Disconnect from BLE device and drop the client.

        Explicitly unsubscribes from notifications before disconnecting
        to ensure clean teardown of BLE subscriptions. The client is
        dropped even if it no longer reports being connected, or if BlueZ
        doesn't answer within DISCONNECT_TIMEOUT, so that the next check
        establishes a new connection.

        If client is given, only that connection is dropped: if another task
        has replaced it in the meantime, the new connection is kept.
        """
        async with self._connection_lock:
            if client is None:
                client = self._client
            elif client is not self._client:
                return
            try:
                if client is not None and client.is_connected:
                    await self._unsubscribe(client)
                    await self._disconnect_client(client)
            finally:
                self._client = None
                self._reset_session_state()

    async def _unsubscribe(self, client: BleakClient) -> None:
        """Unsubscribe from notifications, within DISCONNECT_TIMEOUT."""
        try:
            async with asyncio.timeout(DISCONNECT_TIMEOUT):
                if self._v1_notifications_active:
                    await client.stop_notify(CHARACTERISTIC_UUID_TX)
                    _LOGGER.debug("[%s] Unsubscribed from V1 notifications", self.device_name)
                elif self._v2_notifications_active:
                    await client.stop_notify(V2_CHARACTERISTIC_UUID)
                    _LOGGER.debug("[%s] Unsubscribed from V2 notifications", self.device_name)
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug(
                "[%s] Error unsubscribing: %r (continuing with disconnect)",
                self.device_name,
                err,
            )

    async def _disconnect_client(self, client: BleakClient) -> None:
        """Disconnect, giving up after DISCONNECT_TIMEOUT."""
        try:
            async with asyncio.timeout(DISCONNECT_TIMEOUT):
                await client.disconnect()
            _LOGGER.debug("Disconnected from %s", self.address)
        except BleakError as err:
            _LOGGER.debug("Error disconnecting from %s: %s", self.address, err)
        except TimeoutError:
            _LOGGER.warning(
                "[%s] Disconnect timed out after %d seconds, dropping the connection",
                self.device_name,
                DISCONNECT_TIMEOUT,
            )

    def _reset_session_state(self) -> None:
        """Forget the init and subscription state of the BLE connection."""
        self._v2_initialized = False
        self._v2_notifications_active = False
        self._v1_notifications_active = False
        self._time_synced = False

    async def _monitor_connection_health(self) -> None:
        """Monitor connection health and detect stale notifications.

        Runs in background every 30 seconds. If no notifications have
        arrived for NOTIFICATION_STALE_TIMEOUT seconds, disconnects and
        lets the connection watchdog reconnect on next cycle.
        """
        while True:
            try:
                await asyncio.sleep(30)

                # Only check if we expect notifications to be flowing
                notifications_active = (
                    self._v1_notifications_active
                    or self._v2_notifications_active
                )
                if notifications_active and self._last_notification_time:
                    stale_time = time.time() - self._last_notification_time

                    if stale_time > NOTIFICATION_STALE_TIMEOUT:
                        _LOGGER.warning(
                            "[%s] No notifications received for %d seconds, "
                            "reconnecting",
                            self.device_name,
                            int(stale_time),
                        )
                        await self._disconnect()

            except asyncio.CancelledError:
                _LOGGER.debug("Connection health monitor cancelled for %s", self.address)
                break
            except Exception as err:  # pylint: disable=broad-except
                _LOGGER.error(
                    "Error in connection health monitor for %s: %s",
                    self.address,
                    err,
                )

    async def _process_commands(self) -> None:
        """Process commands from the command queue.

        Worker task that processes commands sequentially to prevent
        device conflicts. After each command, requests device status
        for responsive UI feedback.
        """
        while True:
            try:
                # Wait for command
                command_func, future = await self._command_queue.get()

                try:
                    # Ensure we're connected
                    client = await self._ensure_connected()

                    # Execute command
                    result = await command_func(client)
                    future.set_result(result)

                    # Immediately request status for UI feedback
                    await self._request_device_status()

                except Exception as err:  # pylint: disable=broad-except
                    _LOGGER.error(
                        "Error executing command for %s: %s",
                        self.address,
                        err,
                    )
                    future.set_exception(err)
                finally:
                    self._command_queue.task_done()

            except asyncio.CancelledError:
                _LOGGER.debug("Command worker cancelled for %s", self.address)
                break
            except Exception as err:  # pylint: disable=broad-except
                _LOGGER.error(
                    "Error in command worker for %s: %s",
                    self.address,
                    err,
                )

    async def execute_command(self, command_func: Callable) -> Any:
        """Queue a command for execution.

        Commands are executed sequentially to prevent device conflicts.

        Args:
            command_func: Async function that takes BleakClient and returns result.

        Returns:
            Result from command execution.
        """
        future: asyncio.Future = asyncio.Future()
        await self._command_queue.put((command_func, future))
        return await future

    # =========================================================================
    # COMMAND INFRASTRUCTURE
    # =========================================================================

    def _next_sequence(self) -> int:
        """Get next V2 command sequence number (cycles 1-100)."""
        self._sequence_number += 1
        if self._sequence_number > V2_SEQUENCE_MAX:
            self._sequence_number = 1
        return self._sequence_number

    def _build_v2_command(self, cmd: int, payload: bytes = b"") -> bytes:
        """Build a V2 protocol command packet.

        Packet structure: $yw@ + version + sequence + cmd + dataLen(2B) + payload + q!
        """
        seq = self._next_sequence()
        data_len = len(payload)
        packet = (
            V2_HEADER
            + bytes([V2_PROTOCOL_VERSION, seq, cmd])
            + struct.pack(">H", data_len)
            + payload
            + V2_END_MARKER
        )
        _LOGGER.debug(
            "[%s] V2: Built command packet cmd=0x%02x seq=%d len=%d: %s",
            self.device_name,
            cmd,
            seq,
            len(packet),
            packet.hex(),
        )
        return packet

    async def _send_v2_command(
        self, cmd: int, payload: bytes = b"", expect_ack: bool = True
    ) -> bool:
        """Send a V2 command and optionally wait for acknowledgment.

        Args:
            cmd: V2 command ID (e.g. V2_CMD_SET_OPEN).
            payload: Command payload bytes.
            expect_ack: If True, wait up to 5 seconds for ResultRes response.

        Returns:
            True if command was sent (and acked if expected), False on failure.
        """
        try:
            client = await self._ensure_connected()
            packet = self._build_v2_command(cmd, payload)

            if expect_ack:
                self._pending_ack = asyncio.Future()
                self._pending_ack_cmd = cmd

            await client.write_gatt_char(
                V2_CHARACTERISTIC_UUID, packet, response=False
            )
            _LOGGER.info(
                "[%s] V2: Sent command 0x%02x (%d bytes payload)",
                self.device_name,
                cmd,
                len(payload),
            )

            if expect_ack:
                try:
                    result = await asyncio.wait_for(self._pending_ack, timeout=5.0)
                    _LOGGER.info(
                        "[%s] V2: Command 0x%02x ack: %s",
                        self.device_name,
                        cmd,
                        "success" if result else "failed",
                    )
                    return result
                except asyncio.TimeoutError:
                    _LOGGER.warning(
                        "[%s] V2: Command 0x%02x ack timeout (5s)",
                        self.device_name,
                        cmd,
                    )
                    return False
                finally:
                    self._pending_ack = None
                    self._pending_ack_cmd = None

            return True

        except BleakError as err:
            _LOGGER.error(
                "[%s] V2: Failed to send command 0x%02x: %s",
                self.device_name,
                cmd,
                err,
            )
            self._pending_ack = None
            self._pending_ack_cmd = None
            return False

    async def _send_v1_command(self, command: str) -> bool:
        """Send a V1 ASCII command to the device.

        Note: V1 command wire format is still being reverse-engineered.
        Writes currently succeed but the device silently ignores them.
        Command entities (buttons/switches/light) are not exposed for V1
        devices until this is resolved.

        Args:
            command: ASCII command string (e.g. "relayOn", "reset").

        Returns:
            True if the BLE write succeeded, False on failure.
        """
        try:
            client = await self._ensure_connected()
            cmd_bytes = command.encode("ascii")
            await client.write_gatt_char(
                V1_CHARACTERISTIC_UUID_CMD, cmd_bytes, response=True,
            )
            _LOGGER.info(
                "[%s] V1: Sent command '%s' (%d bytes)",
                self.device_name,
                command,
                len(cmd_bytes),
            )
            return True
        except BleakError as err:
            _LOGGER.error(
                "[%s] V1: Failed to send command '%s': %s",
                self.device_name,
                command,
                err,
            )
            return False

    # =========================================================================
    # PROTOCOL-AWARE COMMAND METHODS (called by entity classes)
    # =========================================================================

    async def async_set_relay(self, on: bool) -> bool:
        """Set the power relay on or off.

        V2: SetOpen command with explicit ON/OFF payload.
        V1: "relayOn" command toggles the relay (no separate off command).

        Args:
            on: True to turn relay on, False to turn off.

        Returns:
            True on success, False on failure.
        """
        if self._is_v2_protocol:
            payload = bytes([V2_RELAY_ON if on else V2_RELAY_OFF])
            return await self._send_v2_command(V2_CMD_SET_OPEN, payload)
        else:
            # V1 relay command is a toggle — "relayOn" switches the current state
            return await self._send_v1_command(V1_CMD_RELAY_ON)

    async def async_reset_energy(self) -> bool:
        """Reset the cumulative energy counter to zero.

        Returns:
            True on success, False on failure.
        """
        if self._is_v2_protocol:
            success = await self._send_v2_command(V2_CMD_ENERGY_RESET)
        else:
            success = await self._send_v1_wire_command(
                V1_ENERGY_RESET_PAYLOAD, "energy reset"
            )
        if success:
            # Withhold the total until Line 2 reports its reset counter too
            self._line_2_energy = None
        return success

    async def async_sync_time(self) -> bool:
        """Sync the device clock to the current system time.

        V2: SetTime with 6-byte payload [yr-2000, month+1, day, hr, min, sec].
        V1: "setTime" ASCII command.

        Returns:
            True on success, False on failure.
        """
        if self._is_v2_protocol:
            now = datetime.now()
            payload = bytes([
                now.year - 2000,
                now.month + 1,
                now.day,
                now.hour,
                now.minute,
                now.second,
            ])
            _LOGGER.debug(
                "[%s] V2: SetTime payload: %s",
                self.device_name,
                payload.hex(),
            )
            return await self._send_v2_command(V2_CMD_SET_TIME, payload)
        else:
            return await self._send_v1_command(V1_CMD_SET_TIME)

    async def async_set_backlight(self, level: int) -> bool:
        """Set the device backlight/LED brightness.

        Args:
            level: Brightness level (0-5 for V2, 0-4 for V1).

        Returns:
            True on success, False on failure.
        """
        if self._is_v2_protocol:
            level = max(0, min(level, V2_BACKLIGHT_MAX))
            return await self._send_v2_command(
                V2_CMD_SET_BACKLIGHT, bytes([level])
            )
        else:
            level = max(0, min(level, V1_BACKLIGHT_MAX))
            return await self._send_v1_wire_command(
                V1_BACKLIGHT_PAYLOAD_PREFIX + bytes([level]),
                f"backlight level {level}",
            )

    async def async_set_neutral_detection(self, enable: bool) -> bool:
        """Enable or disable neutral detection monitoring (V2 only).

        Args:
            enable: True to enable monitoring, False to disable.

        Returns:
            True on success, False on failure.
        """
        if not self._is_v2_protocol:
            _LOGGER.warning(
                "[%s] Neutral detection control is only available on V2 devices",
                self.device_name,
            )
            return False
        payload = bytes([V2_NEUTRAL_ENABLE if enable else V2_NEUTRAL_DISABLE])
        return await self._send_v2_command(V2_CMD_NEUTRAL_DETECTION, payload)

    async def async_delete_errors(self) -> bool:
        """Delete all error history from the device.

        Returns:
            True on success, False on failure.
        """
        if self._is_v2_protocol:
            return await self._send_v2_command(
                V2_CMD_ERROR_DEL, bytes([0xFF])
            )
        else:
            return await self._send_v1_command(V1_CMD_DELETE_ALL_RECORDS)

    async def async_delete_error_record(self, record_id: int) -> bool:
        """Delete a specific error record by ID (V2 only)."""
        if self._is_v2_protocol:
            payload = struct.pack(">B", record_id)
            return await self._send_v2_command(V2_CMD_ERROR_DEL, payload)
        return False

    @staticmethod
    def _find_v1_write_characteristic(
        client: BleakClient,
    ) -> BleakGATTCharacteristic | None:
        """Return the V1 command write characteristic (0xFFF5), or None.

        Matches the official Gen 1 app: the first 0xFFF5 characteristic in a
        vendor service whose 16-bit UUID starts with 'F' (0000Fxxx). Looking it
        up by service avoids ambiguity if the UUID appears more than once.
        """
        for service in client.services:
            if str(service.uuid).lower()[4:5] != "f":
                continue
            for char in service.characteristics:
                if str(char.uuid).lower() == V1_CHARACTERISTIC_UUID_RX:
                    return char
        return None

    async def async_restart_after_trip(self) -> bool:
        """Restore power after an over-current or missing-neutral trip (V1).

        Sends the same command as the restart button in the official Gen 1
        app: the raw ASCII string "RELAY ON" written to 0xFFF5. The device
        acknowledges with "relay on" on 0xFFE2 (see _notification_handler_v1).

        Only sent on V1 devices, while monitoring is enabled, and while the
        device reports error E3, E4 or E8, the same errors for which the
        official app offers the restart.

        Returns:
            True if the BLE write succeeded, False if refused or failed.
        """
        if self._is_v2_protocol:
            _LOGGER.warning(
                "[%s] Restart after trip is only implemented for V1 devices",
                self.device_name,
            )
            return False
        if not self._monitoring_enabled:
            _LOGGER.warning(
                "[%s] V1: Restart after trip refused, monitoring is off",
                self.device_name,
            )
            return False
        trip_code = self.active_trip_code
        if trip_code is None:
            _LOGGER.warning(
                "[%s] V1: Restart after trip refused, error code is %d "
                "(only sent for E3/E4/E8)",
                self.device_name,
                self._error_code,
            )
            return False

        if not await self._send_v1_wire_command(
            V1_TRIP_RESTART_PAYLOAD, "restart after trip"
        ):
            return False
        self._last_trip_restart_sent = time.time()
        return True

    async def _send_v1_wire_command(self, payload: bytes, description: str) -> bool:
        """Write a raw ASCII command to the V1 command characteristic (0xFFF5).

        Uses the same write type as the official Gen 1 app (without response
        when the characteristic supports it). The device's acknowledgment
        arrives on 0xFFE2 and is recorded by _notification_handler_v1.

        Args:
            payload: Raw ASCII bytes to write, e.g. b"RELAY ON".
            description: Short name of the command, for logging.

        Returns:
            True if the BLE write succeeded, False if refused or failed.
        """
        if not self._monitoring_enabled:
            _LOGGER.warning(
                "[%s] V1: %s refused, monitoring is off", self.device_name, description
            )
            return False
        try:
            client = await self._ensure_connected()
            char = self._find_v1_write_characteristic(client)
            if char is None:
                _LOGGER.error(
                    "[%s] V1: %s failed, characteristic %s not found",
                    self.device_name,
                    description,
                    V1_CHARACTERISTIC_UUID_RX,
                )
                return False

            props = [prop.lower() for prop in char.properties]
            if "write-without-response" in props:
                response = False
            elif "write" in props:
                response = True
            else:
                _LOGGER.error(
                    "[%s] V1: %s failed, %s is not writable (%s)",
                    self.device_name,
                    description,
                    V1_CHARACTERISTIC_UUID_RX,
                    props,
                )
                return False

            await client.write_gatt_char(char, payload, response=response)
            self._last_v1_command = (description, time.time())
            _LOGGER.info(
                "[%s] V1: Sent %s (%r, response=%s)",
                self.device_name,
                description,
                payload,
                response,
            )
            return True
        except (BleakError, UpdateFailed) as err:
            _LOGGER.error(
                "[%s] V1: Failed to send %s: %s", self.device_name, description, err
            )
            return False

    async def _request_device_status(self) -> None:
        """Request current status from device.

        Subscribes to TX characteristic to receive device data.
        Called after commands to provide responsive UI feedback.
        Routes to appropriate protocol handler based on device type.
        On first connection, probes BLE services to confirm protocol.
        """
        if not self._protocol_detected_by_service:
            client = await self._ensure_connected()
            detected = await self._detect_protocol_by_service(client)
            if detected != self._is_v2_protocol:
                _LOGGER.warning(
                    "[%s] Protocol mismatch: name suggested %s, "
                    "service detected %s. Using service detection.",
                    self.device_name,
                    "V2" if self._is_v2_protocol else "V1",
                    "V2" if detected else "V1",
                )
                self._is_v2_protocol = detected
            self._protocol_detected_by_service = True

        if self._is_v2_protocol:
            await self._request_device_status_v2()
        else:
            await self._request_device_status_v1()

    async def _request_device_status_v1(self) -> None:
        """Ensure V1 device has an active persistent notification subscription.

        V1 devices stream data continuously at ~1s intervals. This method
        subscribes once and keeps the subscription active. Data is pushed to
        entities via async_set_updated_data() in the notification handler.
        Called by the connection watchdog to reconnect if needed.
        """
        client = await self._ensure_connected()
        try:
            if not self._v1_notifications_active:
                self._data_buffer = bytearray()

                _LOGGER.info(
                    "[%s] V1: Subscribing to persistent notifications on %s",
                    self.device_name,
                    CHARACTERISTIC_UUID_TX,
                )

                await client.start_notify(
                    CHARACTERISTIC_UUID_TX, self._notification_handler_v1
                )
                self._v1_notifications_active = True

                # Wait briefly for initial data
                await asyncio.sleep(DATA_COLLECTION_TIMEOUT)

            # Auto-sync clock on first connect
            if not self._time_synced and self._v1_notifications_active:
                self._time_synced = True
                try:
                    await self.async_sync_time()
                except Exception as err:  # pylint: disable=broad-except
                    _LOGGER.debug("[%s] V1: Auto time sync failed: %s", self.device_name, err)

            self._last_activity_time = time.time()

        except BleakError as err:
            _LOGGER.debug("[%s] V1: Error setting up subscription: %s", self.device_name, err)
            # The connection may be stale (e.g. BlueZ already removed its GATT
            # objects while the client still reports being connected). Drop it,
            # so that the next check establishes a new connection instead of
            # retrying on the same one.
            await self._disconnect(client)

    async def _request_device_status_v2(self) -> None:
        """Ensure V2 device has an active persistent notification subscription.

        V2 protocol requires an initialization command on first connection,
        then the device streams data continuously. This method subscribes
        once and keeps the subscription active. Data is pushed to entities
        via async_set_updated_data() in the notification handler.
        Called by the connection watchdog to reconnect if needed.
        """
        client = await self._ensure_connected()
        try:
            # Send initialization command if not yet done
            if not self._v2_initialized:
                self._data_buffer = bytearray()
                _LOGGER.debug(
                    "[%s] V2: Sending init command: %s",
                    self.device_name,
                    V2_INIT_COMMAND.hex(),
                )
                try:
                    await client.write_gatt_char(
                        V2_CHARACTERISTIC_UUID,
                        V2_INIT_COMMAND,
                        response=False,
                    )
                    self._v2_initialized = True
                    _LOGGER.info(
                        "[%s] V2: Initialization command sent successfully",
                        self.device_name,
                    )
                except BleakError as err:
                    _LOGGER.error(
                        "[%s] V2: Failed to send init command: %s",
                        self.device_name,
                        err,
                    )
                    raise

            if not self._v2_notifications_active:
                self._data_buffer = bytearray()

                _LOGGER.info(
                    "[%s] V2: Subscribing to persistent notifications on %s",
                    self.device_name,
                    V2_CHARACTERISTIC_UUID,
                )

                await client.start_notify(
                    V2_CHARACTERISTIC_UUID, self._notification_handler_v2
                )
                self._v2_notifications_active = True

                # Wait briefly for initial data
                await asyncio.sleep(DATA_COLLECTION_TIMEOUT)

            # Auto-sync clock on first connect
            if not self._time_synced and self._v2_notifications_active:
                self._time_synced = True
                try:
                    await self.async_sync_time()
                except Exception as err:  # pylint: disable=broad-except
                    _LOGGER.debug("[%s] V2: Auto time sync failed: %s", self.device_name, err)

            self._last_activity_time = time.time()

        except BleakError as err:
            _LOGGER.debug(
                "[%s] V2: Error setting up subscription: %s",
                self.device_name,
                err,
            )
            # See _request_device_status_v1: drop a possibly stale connection.
            await self._disconnect(client)

    async def _async_update_data(self) -> dict[str, Any]:
        """Connection watchdog - ensures subscription is active.

        Real-time data arrives via push notifications in the protocol-
        specific notification handlers. This method only runs on the
        CONNECTION_CHECK_INTERVAL to verify the subscription is still
        active and reconnect if needed.

        Returns:
            Dictionary of current sensor values (cached, updated by push).
        """
        try:
            # Don't reconnect if monitoring was disabled
            if not self._monitoring_enabled:
                _LOGGER.debug("Monitoring disabled, skipping connection check for %s", self.address)
                return self.data or {}

            # Don't interfere if commands are pending
            if not self._command_queue.empty():
                _LOGGER.debug("Commands pending, skipping check for %s", self.address)
                return self.data or {}

            # Ensure subscription/connection is active
            await self._request_device_status()

            # Return the last published data. Publishing fresh values here
            # would bypass the report interval; the notification handlers
            # publish new values themselves.
            return self.data or self._build_data_dict()

        except BleakError as err:
            raise UpdateFailed(f"BLE communication error: {err}") from err
        except Exception as err:
            raise UpdateFailed(f"Unexpected error: {err}") from err

    # =========================================================================
    # V1 PROTOCOL HANDLERS (PMD/PWS/PMS)
    # =========================================================================

    def _notification_handler_v1(self, sender: int, data: bytearray) -> None:
        """Handle BLE notification data from V1 (legacy) Hughes device.

        Device streams data continuously at ~1s intervals. Each cycle
        sends 40 bytes in two 20-byte chunks. After parsing a complete
        packet, pushes updated data to all entities immediately.
        """
        now = time.time()
        self._notification_count += 1
        interval = now - self._last_notification_time if self._last_notification_time else 0
        self._last_notification_time = now
        self._last_activity_time = now

        _LOGGER.debug(
            "[%s] V1: Notification #%d (+%.2fs) %d bytes from %s: %s",
            self.device_name,
            self._notification_count,
            interval,
            len(data),
            sender,
            data.hex(),
        )

        # Check if this is a V1 error record (starts with 'Er' = 0x45 0x72)
        if len(data) >= 2 and data[0:2] == b'\x45\x72':
            self._parse_error_packet_v1(bytes(data))
            self._publish()
            return

        # Short ASCII command acknowledgments (e.g. "relay on") are not data
        # chunks; appending them would misalign the 40-byte packet buffer.
        if len(data) < CHUNK_SIZE and bytes(data).startswith(
            V1_COMMAND_REPLY_PREFIXES
        ):
            reply = bytes(data).decode("ascii", errors="replace")
            self._last_command_reply = reply
            self._last_command_reply_time = now
            _LOGGER.info("[%s] V1: Command reply: %r", self.device_name, reply)
            if bytes(data) == V1_TRIP_RESTART_REPLY:
                _LOGGER.info(
                    "[%s] V1: Device confirmed restart after trip",
                    self.device_name,
                )
            self._publish(force=True)
            return

        # Append data to buffer
        self._data_buffer.extend(data)

        # Process every complete 40-byte packet currently in the buffer.
        # Dual-line (50A) devices send Line 1 and Line 2 as two complete
        # 40-byte packets concatenated in a single BLE notification, so a
        # single notification can contain more than one packet.
        updated = False
        while len(self._data_buffer) >= TOTAL_DATA_SIZE:
            packet = bytes(self._data_buffer[:TOTAL_DATA_SIZE])
            del self._data_buffer[:TOTAL_DATA_SIZE]
            if self._parse_data_packet_v1(packet):
                updated = True

        # Push updated data to all entities immediately
        if updated and self._line_1_data:
            self._publish()

    def _record_v1_error_code(self, error_code: int) -> None:
        """Store a V1 packet's error code and latch trip errors (E3/E4/E8)."""
        self._error_code = error_code
        if error_code in V1_TRIP_RESTART_ERROR_CODES:
            self._trip_latch = (error_code, time.time())

    def _parse_data_packet_v1(self, packet: bytes) -> bool:
        """Parse a single complete 40-byte V1 data packet.

        Returns:
            True if the packet had a valid data header and was parsed.
        """
        # Log complete raw packet for debugging
        _LOGGER.debug(
            "[%s] V1: Complete packet (%d bytes): %s",
            self.device_name,
            len(packet),
            packet.hex(),
        )

        # Verify header - device sends multiple packet types, only process data packets
        header = packet[BYTE_HEADER_START:BYTE_HEADER_END]
        _LOGGER.debug(
            "[%s] V1: Header bytes: %s (expected: %s)",
            self.device_name,
            header.hex(),
            HEADER_BYTES.hex(),
        )
        if header != HEADER_BYTES:
            _LOGGER.debug(
                "[%s] V1: Skipping non-data packet with header: %s",
                self.device_name,
                header.hex(),
            )
            return False

        # Extract voltage (big-endian int32 / 10000)
        voltage_bytes = packet[BYTE_VOLTAGE_START:BYTE_VOLTAGE_END]
        voltage = struct.unpack(">i", voltage_bytes)[0] / DATA_CONVERSION_FACTOR

        # Extract current (big-endian int32 / 10000)
        current_bytes = packet[BYTE_CURRENT_START:BYTE_CURRENT_END]
        current = struct.unpack(">i", current_bytes)[0] / DATA_CONVERSION_FACTOR

        # Extract power (big-endian int32 / 10000)
        power_bytes = packet[BYTE_POWER_START:BYTE_POWER_END]
        power = struct.unpack(">i", power_bytes)[0] / DATA_CONVERSION_FACTOR

        # Extract cumulative energy (big-endian int32 / 10000)
        energy_bytes = packet[BYTE_ENERGY_START:BYTE_ENERGY_END]
        energy = struct.unpack(">i", energy_bytes)[0] / DATA_CONVERSION_FACTOR

        # Extract error code
        error_code = packet[BYTE_ERROR_CODE]
        self._record_v1_error_code(error_code)

        # Power factor (bytes 20-22, x1000). Inferred from captures, so values
        # outside 0-1 are discarded rather than shown.
        pf_bytes = packet[V1_BYTE_POWER_FACTOR_START:V1_BYTE_POWER_FACTOR_END]
        pf_value = int.from_bytes(pf_bytes, "big") / V1_POWER_FACTOR_DIVISOR
        power_factor: float | None = pf_value if 0.0 <= pf_value <= 1.0 else None

        # Remaining undecoded chunk 2 bytes, logged for further reverse engineering
        _LOGGER.debug(
            "[%s] V1: Power factor raw=%s -> %s; undecoded bytes 23-30=%s 35-36=%s",
            self.device_name,
            pf_bytes.hex(),
            power_factor,
            packet[23:31].hex(),
            packet[35:37].hex(),
        )

        # Extract frequency from chunk 2 (bytes 31-34, int32 / 100)
        freq_bytes = packet[V1_BYTE_FREQUENCY_START:V1_BYTE_FREQUENCY_END]
        freq_raw = struct.unpack(">i", freq_bytes)[0]
        frequency = freq_raw / FREQUENCY_CONVERSION_FACTOR
        _LOGGER.debug(
            "[%s] V1: Frequency raw=%s(%d) = %.2f Hz",
            self.device_name,
            freq_bytes.hex(),
            freq_raw,
            frequency,
        )

        # Log parsed values for debugging
        _LOGGER.debug(
            "[%s] V1: Parsed - V=%.2fV I=%.2fA P=%.2fW E=%.2fkWh Err=%d Freq=%.2fHz",
            self.device_name,
            voltage,
            current,
            power,
            energy,
            error_code,
            frequency,
        )

        # Identify which line this data is for (bytes 37-39 in chunk 2)
        line_id = packet[BYTE_LINE_ID_START:BYTE_LINE_ID_END]
        _LOGGER.debug(
            "[%s] V1: Line ID bytes: %s (Line1=%s, Line2=%s)",
            self.device_name,
            line_id.hex(),
            LINE_1_ID.hex(),
            LINE_2_ID.hex(),
        )

        if line_id == LINE_1_ID:
            self._frequency = frequency
            self._power_factor = power_factor
            self._line_1_data = {
                "voltage": voltage,
                "current": current,
                "power": power,
                "energy": energy,
            }
            _LOGGER.debug("[%s] V1: Line 1 data: %s", self.device_name, self._line_1_data)
        elif line_id == LINE_2_ID:
            self._frequency_l2 = frequency
            self._power_factor_l2 = power_factor
            self._line_2_data = {
                "voltage": voltage,
                "current": current,
                "power": power,
                "energy": energy,
            }
            self._line_2_energy = energy
            self._set_dual_line()
            _LOGGER.debug("[%s] V1: Line 2 data: %s", self.device_name, self._line_2_data)
        else:
            _LOGGER.warning("[%s] V1: Unknown line identifier: %s", self.device_name, line_id.hex())

        return True

    # =========================================================================
    # V2 PROTOCOL HANDLERS
    # =========================================================================

    def _notification_handler_v2(self, sender: int, data: bytearray) -> None:
        """Handle BLE notification data from V2 device.

        V2 sends variable-length packets with $yw@ header and q! end marker.
        Each notification is typically a complete packet. After parsing,
        pushes updated data to all entities immediately.
        """
        now = time.time()
        self._notification_count += 1
        interval = now - self._last_notification_time if self._last_notification_time else 0
        self._last_notification_time = now
        self._last_activity_time = now

        _LOGGER.debug(
            "[%s] V2: Notification #%d (+%.2fs) %d bytes from %s: %s",
            self.device_name,
            self._notification_count,
            interval,
            len(data),
            sender,
            data.hex(),
        )

        # V2 typically sends complete packets per notification
        # Parse immediately if we have the header
        if len(data) >= 4 and data[0:4] == V2_HEADER:
            self._parse_data_packet_v2(data)
            # Push updated data to all entities immediately
            if self._line_1_data:
                self._publish()
        else:
            # Buffer data if it doesn't start with header (continuation)
            self._data_buffer.extend(data)
            _LOGGER.debug(
                "[%s] V2: Buffered data, total %d bytes",
                self.device_name,
                len(self._data_buffer),
            )

    def _parse_data_packet_v2(self, data: bytes | bytearray) -> None:
        """Parse V2 data packet.

        Packet structure:
        - Bytes 0-3: Header "$yw@" (0x24797740)
        - Byte 4: Protocol version (0x01)
        - Byte 5: Sequence number (1-100)
        - Byte 6: Command/message type (0x01=DLReport, 0x02=ErrorReport, 0x06=SetTime)
        - Bytes 7-8: Payload length (big-endian, 0x0022=34 single-block, 0x0044=68 dual-block)
        - Bytes 9-42: Line 1 payload (34 bytes per block)
        - Bytes 43-76: Line 2 payload (dual-block only, 50A devices)
        - Last 2 bytes: End marker "q!" (0x7121)
        """
        # Verify absolute minimum: header(4) + version(1) + seq(1) + type(1) + dataLen(2) + end(2) = 11
        # Empty-payload packets (e.g. ErrorReport with 0 records) are exactly 11 bytes.
        # Per-type minimums are checked below after routing.
        if len(data) < 11:
            _LOGGER.debug(
                "[%s] V2: Packet too short (%d bytes), need at least 11",
                self.device_name,
                len(data),
            )
            return

        # Verify header
        header = bytes(data[0:4])
        if header != V2_HEADER:
            _LOGGER.debug(
                "[%s] V2: Invalid header: %s (expected %s)",
                self.device_name,
                header.hex(),
                V2_HEADER.hex(),
            )
            return

        # Get message type and sequence
        msg_type = data[V2_BYTE_MSG_TYPE]
        sequence = data[5]

        _LOGGER.debug(
            "[%s] V2: Packet type=0x%02x seq=%d len=%d",
            self.device_name,
            msg_type,
            sequence,
            len(data),
        )

        # Check for command acknowledgment (ResultRes)
        if msg_type not in (V2_MSG_TYPE_DATA, V2_MSG_TYPE_ERROR):
            if self._pending_ack and self._pending_ack_cmd == msg_type:
                # ResultRes: 1-byte payload, 0x01 = success
                payload_start = 9  # After 9-byte header
                success = (
                    len(data) > payload_start
                    and data[payload_start] == V2_RESULT_SUCCESS
                )
                _LOGGER.debug(
                    "[%s] V2: ResultRes for cmd 0x%02x: %s (raw: %s)",
                    self.device_name,
                    msg_type,
                    "success" if success else "failed",
                    data.hex(),
                )
                if not self._pending_ack.done():
                    self._pending_ack.set_result(success)
            else:
                _LOGGER.debug(
                    "[%s] V2: Non-data packet (type 0x%02x): %s",
                    self.device_name,
                    msg_type,
                    data.hex(),
                )
            return

        if msg_type == V2_MSG_TYPE_ERROR:
            # Sent after every data packet by some devices (WD_E7), so only a
            # change in the records may bypass the report interval.
            self._parse_error_packet_v2(data)
            self._publish()
            return

        # Only parse data packets (DLReport, type 0x01)
        if msg_type != V2_MSG_TYPE_DATA:
            return

        # DLReport requires at least V/I/P bytes
        if len(data) < V2_MIN_DATA_PACKET_SIZE:
            _LOGGER.debug(
                "[%s] V2: DLReport too short (%d bytes), need at least %d",
                self.device_name,
                len(data),
                V2_MIN_DATA_PACKET_SIZE,
            )
            return

        try:
            # Extract Line 1 V/I/P (big-endian uint32 / 10000)
            voltage_bytes = data[V2_BYTE_VOLTAGE_START:V2_BYTE_VOLTAGE_END]
            voltage_raw = struct.unpack(">I", voltage_bytes)[0]
            voltage = voltage_raw / DATA_CONVERSION_FACTOR

            current_bytes = data[V2_BYTE_CURRENT_START:V2_BYTE_CURRENT_END]
            current_raw = struct.unpack(">I", current_bytes)[0]
            current = current_raw / DATA_CONVERSION_FACTOR

            power_bytes = data[V2_BYTE_POWER_START:V2_BYTE_POWER_END]
            power_raw = struct.unpack(">I", power_bytes)[0]
            power = power_raw / DATA_CONVERSION_FACTOR

            # Extract energy if packet is long enough (bytes 21-24)
            energy = 0.0
            if len(data) >= V2_MIN_ENERGY_PACKET_SIZE:
                energy_bytes = data[V2_BYTE_ENERGY_START:V2_BYTE_ENERGY_END]
                energy_raw = struct.unpack(">I", energy_bytes)[0]
                energy = energy_raw / DATA_CONVERSION_FACTOR
                _LOGGER.debug(
                    "[%s] V2: Energy raw=%s(%d) = %.2f kWh",
                    self.device_name,
                    energy_bytes.hex(),
                    energy_raw,
                    energy,
                )

            # Log parsed Line 1 values with raw hex
            _LOGGER.debug(
                "[%s] V2: L1 raw V=%s(%d) I=%s(%d) P=%s(%d)",
                self.device_name,
                voltage_bytes.hex(),
                voltage_raw,
                current_bytes.hex(),
                current_raw,
                power_bytes.hex(),
                power_raw,
            )

            # Store Line 1 data
            self._line_1_data = {
                "voltage": voltage,
                "current": current,
                "power": power,
                "energy": energy,
            }

            # Dual-block layout (50A devices, payload length 0x0044 = 68 bytes)
            is_dual_block = len(data) >= 59 and data[7:9] == b"\x00\x44"

            # Extract extended single-block fields (bytes 25-42) if available
            if len(data) >= V2_MIN_EXTENDED_PACKET_SIZE:
                self._parse_v2_extended_fields(data, is_dual_block)

            self._line_2_data = None
            if is_dual_block:
                self._set_dual_line()
                self._decode_v2_dual_block_line2(data)

            _LOGGER.debug(
                "[%s] V2: Line 1 - V=%.2fV I=%.2fA P=%.2fW E=%.2fkWh",
                self.device_name,
                voltage,
                current,
                power,
                energy,
            )
            _LOGGER.debug("[%s] V2: Line 1 data: %s", self.device_name, self._line_1_data)

        except struct.error as err:
            _LOGGER.error(
                "[%s] V2: Parse error at struct unpack: %s (data: %s)",
                self.device_name,
                err,
                data.hex(),
            )
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error(
                "[%s] V2: Unexpected parse error: %s (data: %s)",
                self.device_name,
                err,
                data.hex(),
            )

    def _parse_v2_extended_fields(
        self, data: bytes | bytearray, is_dual_block: bool = False
    ) -> None:
        """Parse V2 extended fields from single-block payload bytes 25-42.

        These fields are confirmed by the Android app source code and, for
        power factor/neutral monitoring, by a packet capture reported in
        issue #14. Byte 42 is relay status (0x00=ON) on single-block (30A)
        packets. On dual-block (50A) packets the low bit is a block/line
        identifier, bit 0x10 is set after a commanded open, and an E3/E4/E8
        trip also counts as open (experimental, issues #17/#26) - pass is_dual_block to select the right meaning.
        """
        # Power factor (bytes 25-28, uint32 / 1000)
        pf_bytes = data[V2_BYTE_POWER_FACTOR_START:V2_BYTE_POWER_FACTOR_END]
        pf_raw = struct.unpack(">I", pf_bytes)[0]
        power_factor = pf_raw / 1000
        self._power_factor = power_factor

        # Output voltage (bytes 29-32, uint32 / 10000)
        # Only V8/V9/E8/E9 models report real output voltage here.
        # On V5/E5/V6/E6 models this field mirrors the energy counter.
        out_v_bytes = data[V2_BYTE_OUTPUT_VOLTAGE_START:V2_BYTE_OUTPUT_VOLTAGE_END]
        out_v_raw = struct.unpack(">I", out_v_bytes)[0]
        output_voltage = out_v_raw / DATA_CONVERSION_FACTOR
        if self.has_booster:
            self._output_voltage = output_voltage
        else:
            self._output_voltage = None

        # Backlight level (byte 33, 0-5)
        self._backlight = data[V2_BYTE_BACKLIGHT]

        # Neutral monitoring setting (byte 34, 0x00=enabled, 0x01=bypassed).
        # A real lost-neutral fault is reported separately via error code 8.
        neutral_monitoring = data[V2_BYTE_NEUTRAL_MONITORING]
        self._neutral_monitoring = neutral_monitoring

        # Boost mode (byte 35, 0=off, 1=active)
        boost = data[V2_BYTE_BOOST_MODE]
        self._boost_mode = boost

        # Temperature (byte 36, degrees C)
        temperature = data[V2_BYTE_TEMPERATURE]
        self._temperature = temperature

        # Frequency (bytes 37-40, uint32 / 100)
        freq_bytes = data[V2_BYTE_FREQUENCY_START:V2_BYTE_FREQUENCY_END]
        freq_raw = struct.unpack(">I", freq_bytes)[0]
        frequency = freq_raw / FREQUENCY_CONVERSION_FACTOR
        self._frequency = frequency

        # Error code (byte 41)
        error_code = data[V2_BYTE_ERROR_CODE]
        self._error_code = error_code

        # Byte 42: relay status on single-block (30A) packets (0x00=ON).
        # On dual-block (50A) packets the low bit is the block/line ID and
        # bit 0x10 is set while the relay is open after a commanded open
        # (experimental: WD_E7 and WD_E5, issues #17/#26). A trip (E3/E4/E8)
        # leaves that bit clear (seen for E8 on a WD_E5, issue #26) but opens
        # the relay, so those errors also count. Stored as 0x10 (open) or
        # 0x00 (on) so the entities' 0x00 = ON check still works.
        byte_42 = data[V2_BYTE_LINE_ID]
        if is_dual_block:
            tripped = (
                error_code in V2_DUAL_BLOCK_TRIP_ERROR_CODES
                or data[V2_DUAL_BLOCK_L2_ERROR_CODE] in V2_DUAL_BLOCK_TRIP_ERROR_CODES
            )
            open_bit = byte_42 & V2_DUAL_BLOCK_RELAY_OPEN_BIT
            self._relay_status = V2_DUAL_BLOCK_RELAY_OPEN_BIT if tripped else open_bit
        else:
            self._relay_status = byte_42

        # Structured debug log for all extended fields
        out_v_label = "%.2fV" % output_voltage if self.has_booster else "%.2fV(suppressed-mirrors-energy)" % output_voltage
        _LOGGER.debug(
            "[%s] V2: Extended fields - pf=%s(%.3f) outV=%s(%s) "
            "backlight=%d neutral_monitoring=%d boost=%d temp=%d°C "
            "freq=%s(%.2fHz) error=%d %s=0x%02x",
            self.device_name,
            pf_bytes.hex(),
            power_factor,
            out_v_bytes.hex(),
            out_v_label,
            data[33],  # backlight
            neutral_monitoring,
            boost,
            temperature,
            freq_bytes.hex(),
            frequency,
            error_code,
            "line_id" if is_dual_block else "relay",
            byte_42,
        )

        # Warn on unexpected values for beta testing
        if temperature > 100:
            _LOGGER.warning(
                "[%s] V2: Unexpected temperature value: %d°C (raw byte 36 = 0x%02x)",
                self.device_name,
                temperature,
                temperature,
            )
        if not is_dual_block and byte_42 not in (0x00, 0x01, 0x02):
            _LOGGER.warning(
                "[%s] V2: Unknown relay status: 0x%02x (expected 0x00/0x01/0x02)",
                self.device_name,
                byte_42,
            )

    def _decode_v2_dual_block_line2(
        self, data: bytes | bytearray
    ) -> None:
        """Decode Line 2 for V2 packets with dual 34-byte data blocks.

        Used by Gen 2 50A devices. Payload length 0x0044 (68) indicates
        two 34-byte blocks:
        - Block 1 starts at byte 9 (Line 1 V/I/P/E + extended fields)
        - Block 2 starts at byte 43 (Line 2 V/I/P/E + extended fields)
        """
        l2_voltage_bytes = data[V2_DUAL_BLOCK_L2_VOLTAGE_START:V2_DUAL_BLOCK_L2_VOLTAGE_END]
        l2_current_bytes = data[V2_DUAL_BLOCK_L2_CURRENT_START:V2_DUAL_BLOCK_L2_CURRENT_END]
        l2_power_bytes = data[V2_DUAL_BLOCK_L2_POWER_START:V2_DUAL_BLOCK_L2_POWER_END]
        l2_energy_bytes = data[V2_DUAL_BLOCK_L2_ENERGY_START:V2_DUAL_BLOCK_L2_ENERGY_END]

        l2_voltage = struct.unpack(">I", l2_voltage_bytes)[0] / DATA_CONVERSION_FACTOR
        l2_current = struct.unpack(">I", l2_current_bytes)[0] / DATA_CONVERSION_FACTOR
        l2_power = struct.unpack(">I", l2_power_bytes)[0] / DATA_CONVERSION_FACTOR
        l2_energy = struct.unpack(">I", l2_energy_bytes)[0] / DATA_CONVERSION_FACTOR

        if not (V2_VOLTAGE_MIN <= l2_voltage <= V2_VOLTAGE_MAX):
            _LOGGER.debug(
                "[%s] V2: Dual-block L2 voltage %.2fV out of range, skipping",
                self.device_name,
                l2_voltage,
            )
            return
        if not (0.0 <= l2_current <= 80.0):
            return
        if not (0.0 <= l2_power <= 20000.0):
            return
        if not (0.0 <= l2_energy <= 10_000_000.0):
            return

        _LOGGER.debug(
            "[%s] V2: Dual-block L2 raw V=%s I=%s P=%s E=%s",
            self.device_name,
            l2_voltage_bytes.hex(),
            l2_current_bytes.hex(),
            l2_power_bytes.hex(),
            l2_energy_bytes.hex(),
        )

        self._line_2_data = {
            "voltage": l2_voltage,
            "current": l2_current,
            "power": l2_power,
            "energy": l2_energy,
        }
        self._line_2_energy = l2_energy

        _LOGGER.debug(
            "[%s] V2: Line 2 - V=%.2fV I=%.2fA P=%.2fW E=%.2fkWh (dual-block)",
            self.device_name,
            l2_voltage,
            l2_current,
            l2_power,
            l2_energy,
        )

        # Parse Line 2 extended fields if available (bytes 59-76)
        if len(data) >= 77:
            l2_pf_bytes = data[V2_DUAL_BLOCK_L2_POWER_FACTOR_START:V2_DUAL_BLOCK_L2_POWER_FACTOR_END]
            l2_power_factor = struct.unpack(">I", l2_pf_bytes)[0] / 1000
            self._power_factor_l2 = l2_power_factor
            l2_out_v_bytes = data[V2_DUAL_BLOCK_L2_OUTPUT_VOLTAGE_START:V2_DUAL_BLOCK_L2_OUTPUT_VOLTAGE_END]
            l2_out_v = struct.unpack(">I", l2_out_v_bytes)[0] / DATA_CONVERSION_FACTOR
            # Neutral monitoring is a single physical setting shared by both lines;
            # logged here only to confirm it matches Line 1's byte.
            l2_neutral_monitoring = data[V2_DUAL_BLOCK_L2_NEUTRAL_MONITORING]
            l2_boost = data[V2_DUAL_BLOCK_L2_BOOST_MODE]
            l2_temp = data[V2_DUAL_BLOCK_L2_TEMPERATURE]
            l2_freq_bytes = data[V2_DUAL_BLOCK_L2_FREQUENCY_START:V2_DUAL_BLOCK_L2_FREQUENCY_END]
            l2_freq = struct.unpack(">I", l2_freq_bytes)[0] / FREQUENCY_CONVERSION_FACTOR
            self._frequency_l2 = l2_freq
            l2_error = data[V2_DUAL_BLOCK_L2_ERROR_CODE]
            # Line ID (not relay state) - see _parse_v2_extended_fields
            l2_line_id = data[V2_DUAL_BLOCK_L2_LINE_ID]

            _LOGGER.debug(
                "[%s] V2: Dual-block L2 extended - pf=%.3f outV=%.2fV neutral_monitoring=%d "
                "boost=%d temp=%d°C freq=%.2fHz error=%d line_id=0x%02x",
                self.device_name,
                l2_power_factor,
                l2_out_v,
                l2_neutral_monitoring,
                l2_boost,
                l2_temp,
                l2_freq,
                l2_error,
                l2_line_id,
            )

    def _parse_error_packet_v1(self, data: bytes) -> None:
        """Parse a single V1 error record (16-byte chunk starting with 'Er' = 0x4572)."""
        if len(data) < 16 or data[0:2] != b'\x45\x72':
            return

        record_id = data[2]
        s_year, s_month, s_day, s_hour, s_min = data[4], data[5], data[6], data[7], data[8]
        start_time = f"20{s_year:02d}-{s_month:02d}-{s_day:02d} {s_hour:02d}:{s_min:02d}"

        e_year = data[9]
        if e_year == 0x55:
            end_time = "Ongoing"
        else:
            e_month, e_day, e_hour, e_min = data[10], data[11], data[12], data[13]
            end_time = f"20{e_year:02d}-{e_month:02d}-{e_day:02d} {e_hour:02d}:{e_min:02d}"

        error_code_id = data[15]
        error_string = ERROR_CODES.get(error_code_id, f"Unknown Error ({error_code_id})")

        record = {
            "record_id": record_id,
            "error_code": error_code_id,
            "description": error_string,
            "start_time": start_time,
            "end_time": end_time,
        }

        for i, existing in enumerate(self._errors):
            if existing["record_id"] == record_id:
                self._errors[i] = record
                _LOGGER.debug("[%s] V1: Updated error record %d: %s", self.device_name, record_id, error_string)
                return

        self._errors.append(record)
        _LOGGER.debug("[%s] V1: Parsed error record %d: %s", self.device_name, record_id, error_string)

    def _parse_error_packet_v2(self, data: bytes | bytearray) -> None:
        """Parse V2 ErrorReport packet (0x02): 16-byte records starting at payload offset 9."""
        payload_len = struct.unpack(">H", data[7:9])[0]
        payload = data[9:9 + payload_len]

        parsed_errors = []
        for i in range(0, len(payload), 16):
            chunk = payload[i:i + 16]
            if len(chunk) < 16:
                break

            record_id = chunk[2]
            s_year, s_month, s_day, s_hour, s_min = chunk[4], chunk[5], chunk[6], chunk[7], chunk[8]
            start_time = f"20{s_year:02d}-{s_month:02d}-{s_day:02d} {s_hour:02d}:{s_min:02d}"

            e_year = chunk[9]
            if e_year == 0x55:
                end_time = "Ongoing"
            else:
                e_month, e_day, e_hour, e_min = chunk[10], chunk[11], chunk[12], chunk[13]
                end_time = f"20{e_year:02d}-{e_month:02d}-{e_day:02d} {e_hour:02d}:{e_min:02d}"

            error_code_id = chunk[15]
            error_string = ERROR_CODES.get(error_code_id, f"Unknown Error ({error_code_id})")

            parsed_errors.append({
                "record_id": record_id,
                "error_code": error_code_id,
                "description": error_string,
                "start_time": start_time,
                "end_time": end_time,
            })

        self._errors = parsed_errors
        _LOGGER.debug("[%s] V2: Parsed %d error records", self.device_name, len(self._errors))

    def _publish(self, force: bool = False) -> None:
        """Push the latest values to entities, honouring the report interval.

        In instantaneous mode every call publishes. In interval mode routine
        data is published at most once per interval; the values are simply the
        latest parsed sample, never an average. These publish immediately: a
        change of error code, error records, relay status, neutral detection
        setting or backlight level (so a switch or light the user just changed
        doesn't snap back), and force=True (command replies).
        """
        now = time.monotonic()
        status = (
            self._error_code,
            self._relay_status,
            self._neutral_monitoring,
            self._backlight,
            tuple(tuple(record.values()) for record in self._errors),
        )
        if (
            not force
            and self.report_mode == REPORT_MODE_INTERVAL
            and status == self._last_published_status
            and now - self._last_publish_time < self.report_interval
        ):
            return
        self._last_publish_time = now
        self._last_published_status = status
        self.async_set_updated_data(self._build_data_dict())

    def _build_data_dict(self) -> dict[str, Any]:
        """Build data dictionary for entities."""
        data = {}

        # Line 1 data (always present)
        if self._line_1_data:
            data[SENSOR_VOLTAGE_L1] = self._line_1_data.get("voltage")
            data[SENSOR_CURRENT_L1] = self._line_1_data.get("current")
            data[SENSOR_POWER_L1] = self._line_1_data.get("power")
            # Cumulative energy: sum L1 + L2 for 50A devices. Not every
            # packet has valid L2 data (V1 sends the lines separately, and a
            # V2 packet's L2 block may be out of range, e.g. during a voltage
            # sag), so the last known L2 energy is used, and the total is
            # withheld until it's known. Reporting L1 alone would make Home
            # Assistant record a meter reset and count the whole total again.
            total_energy = self._line_1_data.get("energy")
            if self._is_dual_line:
                # Per-line energy counters (50A devices only). Line 2 uses the
                # last known value for the same reason as the total.
                data[SENSOR_ENERGY_L1] = total_energy
                if self._line_2_energy is not None:
                    data[SENSOR_ENERGY_L2] = self._line_2_energy
                if total_energy is None or self._line_2_energy is None:
                    total_energy = None
                else:
                    total_energy += self._line_2_energy
            data[SENSOR_TOTAL_POWER] = total_energy

        # Line 2 data (50A dual-line units only)
        if self._line_2_data:
            data[SENSOR_VOLTAGE_L2] = self._line_2_data.get("voltage")
            data[SENSOR_CURRENT_L2] = self._line_2_data.get("current")
            data[SENSOR_POWER_L2] = self._line_2_data.get("power")

            # Calculate combined power (Line 1 + Line 2)
            power_l1 = self._line_1_data.get("power", 0)
            power_l2 = self._line_2_data.get("power", 0)
            data[SENSOR_COMBINED_POWER] = power_l1 + power_l2

            # Line 2 frequency (V2 dual-block only)
            data[SENSOR_FREQUENCY_L2] = self._frequency_l2
            data[SENSOR_POWER_FACTOR_L2] = self._power_factor_l2

        # Error information
        data[SENSOR_ERROR_CODE] = self._error_code
        data[SENSOR_ERROR_TEXT] = ERROR_CODES.get(self._error_code, "Unknown Error")

        # New sensors
        data[SENSOR_FREQUENCY] = self._frequency
        data[SENSOR_OUTPUT_VOLTAGE] = self._output_voltage
        data[SENSOR_TEMPERATURE] = self._temperature
        data[SENSOR_RELAY_STATUS] = self._relay_status
        data[SENSOR_BOOST_MODE] = self._boost_mode
        # Neutral problem (PROBLEM binary sensor): a real lost-neutral fault,
        # not the monitoring on/off setting. See issue #14.
        data[SENSOR_NEUTRAL_DETECTION] = self._error_code == 8
        # Neutral Detection Control switch's real device-reported state
        # (0x00 = monitoring enabled, 0x01 = bypassed).
        data[SENSOR_NEUTRAL_MONITORING_ENABLED] = (
            self._neutral_monitoring == 0x00 if self._neutral_monitoring is not None else None
        )
        data[SENSOR_POWER_FACTOR] = self._power_factor
        data[SENSOR_BACKLIGHT] = self._backlight
        data["errors"] = self._errors

        _LOGGER.debug("Built data dict: %s", data)
        return data

    def start_monitoring(self) -> None:
        """Start/restart monitoring and background tasks.

        Called when the monitoring switch is turned on to restart
        the command worker and health monitor tasks.
        """
        self._monitoring_enabled = True
        self._start_background_tasks()
        _LOGGER.debug("Monitoring started for %s", self.address)

    async def async_disconnect(self) -> None:
        """Disconnect from device and cleanup background tasks."""
        # Mark monitoring as disabled (sensors become unavailable)
        self._monitoring_enabled = False

        # Cancel background tasks
        if self._command_worker_task and not self._command_worker_task.done():
            self._command_worker_task.cancel()
            try:
                await self._command_worker_task
            except asyncio.CancelledError:
                pass

        if self._health_monitor_task and not self._health_monitor_task.done():
            self._health_monitor_task.cancel()
            try:
                await self._health_monitor_task
            except asyncio.CancelledError:
                pass

        # Disconnect from device
        await self._disconnect()
