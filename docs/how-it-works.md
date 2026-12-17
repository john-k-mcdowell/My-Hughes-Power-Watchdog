# How It Works - Hughes Power Watchdog Integration

This document describes the architecture, files, modules, and functions of the Hughes Power Watchdog Home Assistant integration.

## Project Overview

A custom Home Assistant integration that connects directly over Bluetooth Low Energy (BLE) to Hughes Power Watchdog surge protectors (V1: PMD/PWS/PMS, V2: WD_V5/E5/V6/E6/E7), with no ESP32 bridge required (ESPHome Bluetooth proxies also work). It keeps a persistent BLE connection with push notifications, a command queue for device control, and a health monitor for stale connections. The original ESPHome reference implementation is in `Original_Starting_Point/`; protocol byte maps are in `docs/protocol.md`.

## File Structure

```
custom_components/hughes_power_watchdog/
  __init__.py        - Integration setup and teardown
  binary_sensor.py   - Binary sensor entities (boost, neutral fault)
  brand/             - Device icons and logos (icon.png, icon@2x.png, logo.png, logo@2x.png) for HA UI
  button.py          - Button entities (energy reset, error delete, V1 restart after trip)
  config_flow.py     - HA config flow for device discovery/setup
  const.py           - Constants, byte positions, sensor keys, command IDs, error codes
  coordinator.py     - BLE data coordinator (connection, parsing, commands, push updates)
  light.py           - Light entity (backlight brightness control; V2 only, V1 disabled)
  manifest.json      - HA integration manifest with BLE device name filters
  number.py          - Number entity (report interval, 1-3600 s)
  select.py          - Select entity (reporting mode: instantaneous / interval)
  sensor.py          - Sensor entities (voltage, current, power, energy, etc.)
  strings.json       - UI strings for config flow and the select/number entity names (source for translations/en.json)
  switch.py          - Switch entities (monitoring, relay, neutral detection control)
  todo.py            - To-Do list entity showing the device error log
  translations/      - Translated config flow strings (en.json)
  version.py         - Version string
```

## Module Descriptions

### `__init__.py`
Entry point for the integration. Creates the `HughesPowerWatchdogCoordinator`, forwards platform setup to sensor, binary_sensor, switch, button, light, select, number, and todo modules.

### `const.py`
All constants organized by section:
- **Device name prefixes** - V1 (PMD/PWS/PMS) and V2 (WD_V5/WD_E5/WD_V6/WD_E6/WD_E7/WD_V7)
- **V1 protocol** - Service/characteristic UUIDs, byte positions for 40-byte data packets, power factor (bytes 20-22, x1000), frequency field (bytes 31-34), ASCII command strings (relayOn, reset, setTime, backLight, deleteAllRecord)
- **V2 protocol** - Service/characteristic UUID, framing constants ($yw@ header, q! tail), protocol version, sequence max, command IDs (0x01-0x0D), message types, byte positions for all single-block fields (bytes 9-42), dual-block Line 2 fields (bytes 43-76), relay/neutral command payload values, ResultRes success code. Byte 34/68 is the neutral-monitoring enable/bypass setting (not a fault flag). Byte 42 is relay status on single-block (30A) packets; on dual-block (50A) packets its low bit is the block/line ID and bit 0x10 means relay open after a commanded open, and an E3/E4/E8 error also counts as open (experimental, `V2_DUAL_BLOCK_RELAY_OPEN_BIT`, `V2_DUAL_BLOCK_TRIP_ERROR_CODES`, issues #17/#26), as in byte 76 for Line 2.
- **Update-frequency settings** - `REPORT_MODE_INSTANTANEOUS` / `REPORT_MODE_INTERVAL`, `MIN_REPORT_INTERVAL`=1 to `MAX_REPORT_INTERVAL`=3600 s, defaults instantaneous / 30 s, entity keys `SELECT_REPORT_MODE` / `NUMBER_REPORT_INTERVAL`
- **Sensor keys** - String identifiers for all sensor types including backlight
- **Entity keys** - Switch (monitoring, relay, neutral detection control), button (energy reset, error delete, trip restart), light (backlight)
- **Error codes** - E1-E9, F1-F2 mapping dict
- **Backlight ranges** - V1 max=4, V2 max=5
- **`V1_BACKLIGHT_ENTITY_ENABLED`** - Feature flag (False): V1 devices get no Backlight light, because the one Gen 1 device tested has no backlight control. The V1 backlight code is kept so it can be tested on a model that has one

### `coordinator.py`
The core BLE data coordinator. Key responsibilities:
- **Protocol detection** - Two-step: name-based guess, then service UUID confirmation
- **Connection management** - Lock-protected connect/disconnect, exponential backoff retry. If setting up the subscription or V2 init fails with a `BleakError`, the connection is disconnected and the client dropped, so the next check reconnects instead of reusing a stale connection (PR #28). Unsubscribe and disconnect each give up after `DISCONNECT_TIMEOUT` (10 s) so a BlueZ that never answers can't hold the connection lock, and a failed setup drops only the client that failed, not a newer one (PR #29). A BlueZ that stays stuck (keeps reporting the device connected and ignores Disconnect) is an upstream fault the integration can't clear; setup keeps retrying until the adapter or bluetooth service is reset
- **Publish throttling (v0.14)** - `report_mode` / `report_interval` are plain attributes set by the select and number entities (defaults instantaneous / 30 s). All handlers publish through `_publish(force=False)`. In instantaneous mode every call pushes. In interval mode routine data is pushed at most once per interval (monotonic clock); the pushed dict is the latest parsed sample, never an average. Changes of error code, error records, relay status, neutral detection setting or backlight level, and command replies (`force=True`), always push immediately; a repeated identical error report (a WD_E7 sends one after every data packet) is throttled. `_async_update_data` (30 s connection check) returns the cached `self.data` so it never bypasses the interval
- **V1 notification handler** - Buffers incoming chunks and drains every complete 40-byte packet from the buffer per notification (50A dual-line devices send Line 1 and Line 2 as two concatenated packets in one notification), extracts V/I/P/E/error/frequency/power factor per packet, identifies Line 1 vs Line 2
- **V2 notification handler** - Parses $yw@ framed packets, extracts all fields including extended fields (output voltage, frequency, temperature, error code, power factor, boost mode, neutral monitoring setting, relay status [30A: byte 42; 50A: bit 0x10 of byte 42 or an E3/E4/E8 error, experimental], backlight). Also detects ResultRes acknowledgment packets for command responses.
- **V2 dual-block decoder** - Handles 79-byte packets from 50A devices with two 34-byte data blocks
- **Data dict builder** - Assembles all sensor values into dict for entity updates
- **Health monitor** - Background task detecting stale notifications for auto-reconnect
- **Command infrastructure** - Sequential command queue, V2 binary packet builder with sequence tracking and ack parsing, V1 ASCII command sender
- **Protocol-aware command methods** - `async_set_relay()`, `async_reset_energy()`, `async_sync_time()`, `async_set_backlight()`, `async_set_neutral_detection()`, `async_delete_errors()` — each routes to V1 or V2 implementation based on detected protocol
- **Auto clock sync** - Calls `async_sync_time()` on first connection for both V1 and V2

Key methods:
- `_detect_v2_by_name()` - Static, checks device name against V2 prefix list
- `_detect_protocol_by_service()` - Probes BLE service UUIDs
- `_notification_handler_v1()` / `_notification_handler_v2()` - Push notification callbacks
- `_parse_data_packet_v1(packet: bytes) -> bool` - Parses one complete 40-byte V1 packet (sliced from the buffer by the caller); returns `True` if the packet had a valid data header and was parsed
- `_parse_data_packet_v2()` - V2 variable-length packet parser, with ResultRes ack detection
- `_parse_v2_extended_fields(data, is_dual_block)` - Extracts bytes 25-42 (power factor, output voltage [booster models only], freq, temp, error, boost, neutral monitoring setting, backlight). Byte 42 is relay status when `is_dual_block` is False (30A packets), or ignored (block/line ID, not relay state) when True (50A packets)
- `_decode_v2_dual_block_line2()` - Extracts Line 2 from dual-block 50A packets, stores L2 frequency and L2 power factor
- `_build_data_dict()` - Assembles final sensor data dict; Line 2 keys only included when dual-line. On dual-line devices the cumulative energy total is L1 + the last known L2 energy (`_line_2_energy`), and is withheld (`None`) until L2 energy is known, so a packet with invalid L2 data cannot make the total drop and be counted as a meter reset by HA. The per-line energy keys (`energy_line_1`, `energy_line_2`) are only included on dual-line devices, with Line 2 also taken from `_line_2_energy`
- `_reset_session_state()` - Clears V2 init, notification-subscription and time-sync flags. Called on disconnect and whenever a new BLE connection is established, so a connection dropped by the device is re-initialized immediately
- `_set_dual_line()` - Marks the device as dual-line (50A) the first time Line 2 data is seen (V1 Line 2 packet or V2 dual-block packet) and persists it in the config entry (`CONF_DUAL_LINE`)
- `_next_sequence()` - V2 sequence number (1-100 cycling)
- `_build_v2_command()` - Constructs $yw@ framed command packet
- `_send_v2_command()` - Sends V2 command, optionally waits for ResultRes ack (5s timeout)
- `_send_v1_wire_command(payload, description)` - Writes a raw ASCII command to the V1 command characteristic `0xFFF5` (found by `_find_v1_write_characteristic()`; write-without-response when supported). Used by restart after trip, V1 energy reset (`RESEt`) and V1 backlight (`SET:BL<n>`). Records the command for `v1_command_info`; refuses when monitoring is off. Acks (`RESET`, `set:bl..`, `relay on`) arrive on `0xFFE2` and are recorded by `_notification_handler_v1`
- `_send_v1_command()` - Writes ASCII command to V1 command characteristic `0x1003` (write-with-response). Legacy path: it sends the app's enum names rather than the real wire strings, so the device ignores them and these V1 command entities are not exposed (see `docs/protocol.md`).
- `async_restart_after_trip()` - V1 only. Writes the raw ASCII `RELAY ON` to `0xFFF5` (found via `_find_v1_write_characteristic()`), only while monitoring is on and a trip error (E3/E4/E8) has been seen within `V1_TRIP_LATCH_SECONDS` (`active_trip_code`). The latch exists because 50A devices send Line 1 and Line 2 as separate packets that each overwrite the stored error code; `_record_v1_error_code()` stores the code and latches trip errors. The device's `relay on` acknowledgment arrives on `0xFFE2`; `_notification_handler_v1()` records short ASCII command replies separately from the 40-byte data buffer.

Key properties:
- `is_v2_protocol` - True for V2 devices (WD_V5/E5/V6/E6)
- `is_dual_line` - True once the device is known to have a second line (50A). Remembered in the config entry across restarts, so Line 2 sensors exist immediately after a restart
- `has_booster` - True for V8/V9/E8/E9 models that report real output voltage (V5/E5/V6/E6 mirror energy counter in that field)

### `select.py` / `number.py`
Configuration entities (EntityCategory.CONFIG, `RestoreEntity`, always available) that set the coordinator's `report_mode` (Instantaneous | Interval) and `report_interval` (1-3600 s). They restore their last value on startup (the number uses `RestoreNumber`, so its value survives while unavailable) and need no integration reload. The number is unavailable while the mode is Instantaneous; the select sends a `SIGNAL_REPORT_MODE_CHANGED_<entry_id>` dispatcher signal so the number rewrites its state.

### `sensor.py`
HA sensor entities:
- `HughesPowerWatchdogVoltageSensor` - Voltage (per-line)
- `HughesPowerWatchdogCurrentSensor` - Current (per-line)
- `HughesPowerWatchdogPowerSensor` - Power (per-line + combined)
- `HughesPowerWatchdogEnergySensor` - Cumulative kWh (total, and per-line on 50A devices)
- `HughesPowerWatchdogErrorCodeSensor` - Error code number
- `HughesPowerWatchdogErrorTextSensor` - Error description text
- `HughesPowerWatchdogFrequencySensor` - AC frequency (Hz)
- `HughesPowerWatchdogFrequencyLineSensor` - Per-line frequency (50A V2 dual-line only, Line 2)
- `HughesPowerWatchdogOutputVoltageSensor` - Output voltage (V2 booster models only: V8/V9/E8/E9)
- `HughesPowerWatchdogTemperatureSensor` - Temperature in Celsius (V2 booster models only; reads zero on non-booster models)
- `HughesPowerWatchdogPowerFactorSensor` - Power factor, unitless ratio (per line). V2 reports it directly; V1 decodes it from packet bytes 20-22 / 1000 (range-checked 0-1; verified on a Gen 1 50A)

Sensor creation is gated by device capabilities:
- **All devices**: Line 1 V/I/P, energy, error code/text, frequency
- **Dual-line (50A) devices** (`coordinator.is_dual_line`): Line 2 V/I/P, combined power, energy Line 1 and Line 2, frequency Line 2. If the device is not yet known to be dual-line at setup (very first connection), a coordinator listener adds these sensors once the first Line 2 data arrives
- **V2 booster devices only** (`coordinator.is_v2_protocol and coordinator.has_booster`): Output voltage, Temperature (V5/E5/V6/E6 have no real values for these — output voltage mirrors the energy counter and temperature reads zero)
- **All devices**: Power factor Line 1, and Line 2 when dual-line

### `binary_sensor.py`
HA binary sensor entities (V2 protocol only):
- `HughesPowerWatchdogRelayStatusSensor` - Power relay ON/OFF (POWER device class). Byte 42 is relay status on single-block (30A) packets, but a block/line identifier (not relay state) on dual-block (50A) packets, so the sensor is unavailable on 50A devices. See issue #14.
- `HughesPowerWatchdogNeutralDetectionSensor` - Neutral problem detected (PROBLEM device class). Reflects error code 8 ("No neutral circuit detected"), not the neutral monitoring enable/bypass setting — see issue #14.
- `HughesPowerWatchdogBoostModeSensor` - Autoformer boost active/inactive. Only created for booster models (`coordinator.has_booster` → V8/V9/E8/E9).

### `button.py`
HA button entities. V2 gets energy reset and error delete; V1 gets restart after trip and energy reset (other V1 command support is work-in-progress):
- `HughesPowerWatchdogEnergyResetButton` - Resets cumulative kWh counter to zero (V2; V1 verified on a 50A: writes `RESEt`, device acks `RESET` and both lines zero; V1 attributes `last_command`, `last_command_sent`, `last_reply`, `last_reply_time`). Raises an error in the UI if the command fails
- `HughesPowerWatchdogErrorDeleteButton` - Deletes all stored error records from device (V2). Raises an error in the UI if the command fails
- `HughesPowerWatchdogTripRestartButton` - Restarts power after an E3/E4/E8 trip (**V1 only**). Raises an error in the UI if no such trip is active or the write fails. Attributes: `last_sent`, `last_reply`, `last_reply_time`. Verified on 30A only; 50A (V1) is untested, see issue #25

### `light.py`
HA light entity with brightness control. **Created on V2 only.** The V1 code path is kept but not exposed (`V1_BACKLIGHT_ENTITY_ENABLED = False` in `const.py`): a Gen 1 50A ignored both the ASCII-digit and raw-byte forms of `SET:BL` and its official app has no backlight setting. When enabled on V1, the light writes `SET:BL` + the level as one raw byte, has no readback so the state is `assumed_state` and restored with `RestoreEntity`:
- `HughesPowerWatchdogBacklightLight` - Device LED backlight brightness
  - Uses `ColorMode.BRIGHTNESS` (HA range 0-255)
  - Maps to discrete device levels: V2 = 0-5 (V1 = 0-4 when V1 commands are enabled)
  - To device: `round(ha_brightness / 255 * max_level)`
  - From device: `device_level / max_level * 255` (V2 reads from data stream byte 33)

### `todo.py`
HA To-Do list platform:
- `HughesPowerWatchdogErrorList` - "Error Log" list built from parsed device error records (`coordinator.data["errors"]`). On V2, checking an item or using the trash can deletes that record from the device via `coordinator.async_delete_error_record()`. On V1 it is read-only (V1 delete commands are not yet functional).

### `switch.py`
HA switch entities:
- `HughesPowerWatchdogMonitoringSwitch` - Enables/disables BLE connection and data streaming (all devices)
- `HughesPowerWatchdogRelaySwitch` - Power relay on/off control (**V2 only** — V1 command support is work-in-progress). `is_on` reads real relay status on single-block (30A) devices; returns `None` (unknown) on dual-block (50A) devices since no relay-status byte is known there (issue #14) — commands still work on both.
- `HughesPowerWatchdogNeutralDetectionControlSwitch` - Enable/disable neutral detection monitoring (V2 only). `is_on` reads the device's real monitoring-enabled/bypassed byte. Distinct from the NeutralDetection binary sensor, which shows fault status (error code 8), not the monitoring setting.

## Data Flow

```
BLE Device
  |
  | (BLE notifications, ~1s intervals)
  v
coordinator._notification_handler_v1/v2()
  |
  | (parse packet, extract fields)
  | (detect ResultRes acks for pending commands)
  v
coordinator._build_data_dict()
  |
  | (_publish: every report, or once per interval; async_set_updated_data)
  v
HA CoordinatorEntity updates -> sensor/binary_sensor/switch/light entities

Commands (reverse direction):
  HA entity action (button press, switch toggle, light brightness)
  |
  v
coordinator.async_set_relay() / async_reset_energy() / async_set_backlight() / etc.
  |
  | (routes to V1 or V2 based on protocol)
  v
coordinator._send_v2_command() or _send_v1_command()
  |
  v
BLE write to device characteristic
```

## Protocol Summary

| Protocol | Packet Size | Encoding | Sensors |
|----------|-------------|----------|---------|
| V1 | 40 bytes (2x20 chunks) | Signed int32/10000 | V, I, P, E, error, frequency, power factor |
| V2 single-block | 45 bytes | Unsigned int32/10000 | V, I, P, E + output V, freq, temp, error, power factor, boost, neutral monitoring, relay status, backlight |
| V2 dual-block | 79 bytes | Same | Same + Line 2 of all fields; byte 42 becomes line ID instead of relay status |

## Command Summary

V1 command wire format is unresolved — writes are accepted by the device but silently ignored. V1 command entities are not exposed in HA; the code paths remain for future work. See `docs/protocol.md` for details.

| Command | V1 (WIP — not exposed) | V2 | Entity Type |
|---------|------------------------|----|-------------|
| Relay on/off | `relayOn` (toggle) | SetOpen 0x0B (explicit on/off) | Switch (V2 only) |
| Energy reset | `RESEt` -> ack `RESET` (verified on V1 50A) | EnergyReset 0x03 | Button |
| Clock sync | `setTime` | SetTime 0x06 | Auto on connect |
| Backlight | `SET:BL` + level (0-4); no ack from the Gen 1 50A tested, so not exposed | SetBacklight 0x07 (0-5) | Light (V2 only) |
| Neutral detection | N/A | NeutralDetection 0x0D | Switch (V2 only) |
| Delete errors | `deleteAllRecord` | ErrorDel 0x05 (0xFF=all) | Button (V2 only) |

## Distribution

The repository is installed through HACS, which Home Assistant 2026.11 and newer provide built in as the **Marketplace**. Both read `hacs.json` (and the `custom_components/hughes_power_watchdog/` folder layout) from the GitHub repository, and both install pre-releases only when the user opts in (HACS: "Show beta versions"; Marketplace: the per-repository **Pre-release** entity). The `Validate` workflow still runs the `hacs/action` check. The integration itself needs no code change for the Marketplace: it doesn't use HACS's internal data, `hass.data["hacs"]`, or its dispatcher signals. User-facing install steps are in the README.

## Tests

`tests/` holds the pytest suite (run with `pytest`; settings in `pytest.ini`, pinned dependencies in `requirements_test.txt`, which uses `pytest-homeassistant-custom-component`). Requires Python 3.13. Locally: `uv venv --python 3.13 .venv`, `uv pip install --prerelease=allow --python .venv/bin/python -r requirements_test.txt` (Home Assistant pins an exact pre-release of one dependency), then `.venv/bin/python -m pytest`. The `Tests` GitHub Action (`.github/workflows/tests.yml`) runs it on pushes and pull requests to `main` and `development`; it is separate from the `Validate` workflow (Hassfest and HACS).

- `conftest.py` - enables custom integrations and shuts down any coordinators a test built, before Home Assistant closes its event loop
- `packets.py` - Packet builders and the real WD_E7 50A packets captured in issue #17
- `test_trip_restart.py` - V1 Restart After Trip: command gating (E3/E4/E8 only, V1 only, monitoring on), 50A trip latch, characteristic lookup and failure paths, write-type selection, ack handling that keeps replies out of the data buffer, the buttons (identity, availability, failures) and button platform setup
- `test_dual_line_energy.py` - 50A detection and persistence, per-line and total energy (V1 and V2), invalid Line 2 handling, energy reset
- `fakes.py` - Fake BLE client with a V1-style GATT table
- `test_v1_commands.py` - V1 energy reset and backlight commands: payloads and clamping, acks, failure handling, light assumed state and restore, button platform setup for V1 and V2, and the light platform (V1 disabled unless the flag is on, V2 always)
- `test_v1_power_factor.py` - V1 power factor decoding (checked against real Gen 1 50A packets and P / (V × I)), range check, sensor creation for V1
- `test_report_interval.py` - Instantaneous vs interval publishing (latest sample, no averaging), forced publishes for error/relay/command replies, cached connection check, select/number set and restore (invalid saved values ignored), defaults
- `test_session_state.py` - Init/subscription state reset on new connections and disconnects

## Version History

See the [GitHub releases page](https://github.com/john-k-mcdowell/My-Hughes-Power-Watchdog/releases) for the full version history and per-release notes.
