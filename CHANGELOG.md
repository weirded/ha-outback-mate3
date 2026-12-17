# Changelog

All notable changes to the integration and the companion add-on. The two
share a single version number.

## 2.4.1 — 2026-12-17

**Security**

- **Add-on base image updated to Alpine 3.22.** The add-on now builds on
  the Home Assistant `3.12-alpine3.22` base image (Python 3.12, unchanged),
  which ships libexpat 2.9.x. This fixes CVE-2025-59375, where a crafted
  XML document could exhaust memory. The add-on parses the MATE3's
  `CONFIG.xml` with Python's XML parser. The integration code is unchanged.

## 2.4.0 — 2026-12-12

**Changes**

- **Device names no longer start with "Outback".** Devices are now called
  "Charge Controller 1", "Inverter 1", "Fndc 1" and "System", because
  the manufacturer field already says "Outback Power". Entity friendly names
  follow the device name, so they read like "Charge Controller 1 Energy
  Today" instead of "Outback Charge Controller 1 Energy Today". Unique IDs,
  device identifiers and entity IDs are unchanged, so dashboards,
  automations and history keep working. If you renamed a device yourself,
  your name stays.

## 2.3.1 — 2026-12-04

**Fixes**

- **No more "Malformed CONFIG.xml" warnings.** The MATE3 rewrites its
  CONFIG.xml every few minutes, and for a few seconds afterwards it serves
  a cut-off copy. The add-on now waits and fetches it again (up to four
  tries, two seconds apart) and only warns if every try comes back
  incomplete.

## 2.3.0 — 2026-12-04

**New hardware support**

- **FX-family inverters.** FX, VFX, GFX, GVFX and GFXR inverters (MATE3
  device type 2) are now recognized and get the usual inverter sensors.
  They're single-leg, so the L2 sensors read 0 and the totals equal L1;
  they don't report grid vs. generator, so Grid Mode stays unknown. Fixes
  #17. Thanks @WyattSmith101.

**Fixes**

- **No more startup errors.** The integration no longer logs "does not
  generate unique IDs" or "Error adding entity" for the System sensors.
  System rollups (From Grid, From Battery, To Loads, Solar Production,
  Solar Production Energy, Battery Voltage) now show unknown until the
  devices they depend on have reported, instead of failing. Thanks
  @WyattSmith101.
- New entities get all-lowercase entity IDs, as Home Assistant now expects.
  Existing entities keep their IDs and history.

**Under the hood**

- The add-on now uses aiohttp 3.14.5.
- CI moved to Home Assistant's maintained add-on build action. It
  test-builds amd64 and aarch64; armhf, armv7 and i386 are still listed and
  still build locally on those systems, but are no longer CI-tested.
- Removed the stale HACS validation workflow and an invalid `hassio` key
  from the integration manifest; Hass.io discovery works as before.

## 2.2.0 — 2026-11-30

**New hardware support**

- **FLEXnet DC (FNDC) battery monitors.** If your system has an FNDC, its
  state of charge, battery voltage, and shunt A/B/C currents now show up as
  live sensors on a new `Outback Fndc <n>` device. A `Battery SOC` sensor on
  the System device averages state of charge across all FNDCs; on systems
  without an FNDC it stays unavailable. Thanks @jacob-r-g.
- **FXR / VFXR inverters.** FXR-family inverters (MATE3 device type 5) are now
  recognized and get the same inverter sensors as Radian models. Voltages are
  reported as-is, so 230 V export VFXR units read correctly instead of being
  scaled like Radian's 120 V-based readings. Thanks @rdstevens-gh-gh.

**Fixes**

- If an inverter block in a MATE3 frame can't be parsed, the other inverters
  keep their usual numbering instead of shifting into its slot, and a mix of
  inverter types on one MATE3 no longer collides on the same inverter number.

**Under the hood**

- The add-on's bundled copy of the integration is back in sync with the
  canonical source (it had drifted to a stale `-dev9` version string).
- The add-on logs complete UDP frames at debug level, not just the first 80
  bytes, which makes captures for new device types usable.
- CI and dependency updates (actions/checkout 7, actions/setup-python 7,
  action-gh-release 3, pytest-homeassistant-custom-component 0.13.205).

## 2.1.0 — 2026-07-17

**Fixes**

- **Inverter battery voltage now reads correctly.** The per-inverter battery
  voltage sensors were stuck at 0 V and now report the real voltage. (The
  system-level battery voltage was already correct.)
- **Charge-controller energy sensors now work.** Each charge controller now
  reports the energy it generated today (kWh) — previously stuck at 0 — plus a
  new daily amp-hour (Ah) total, both resetting at midnight like the MATE3 does.
- **The add-on no longer gets stuck on startup.** If it couldn't refresh the
  bundled integration files in your config folder (for example, when those
  files were owned by a different user), the add-on would restart in a loop and
  never begin relaying telemetry. It now logs a clear, actionable warning and
  starts normally — relaying telemetry never depended on that refresh.

**Under the hood**

- The add-on is now the single source of truth for every MATE3 sensor: it tells
  the integration which sensors exist and how to label them, and the
  integration renders them generically. Sensor names, units, and states now
  stay in lockstep with the add-on automatically.
- If you ever run an add-on newer than your installed integration understands,
  Home Assistant now surfaces a Repair notification asking you to update,
  instead of quietly mis-rendering data.

## 2.0.0 — 2026-04-18

The 2.0 cut. First release of the split architecture. The integration no
longer listens for MATE3 UDP packets directly; a new companion
**Outback MATE3** Home Assistant add-on owns the UDP socket (`host_network: true`)
and streams parsed device state to the integration over WebSocket. This
unblocks **Home Assistant OS** — previously impossible because the core
container couldn't bind UDP reliably — and avoids the Supervised-only
workarounds the 1.x line needed.

The integration is now **bundled inside the add-on** and auto-deploys to
`/config/custom_components/outback_mate3/` on the add-on's first start. One
install, one device entry in **Settings → Devices & Services → Discovered**
(via Hass.io discovery), done.

### Breaking changes

- The integration by itself no longer works. Install the companion add-on
  from this repository (**Settings → Add-ons → ⋮ → Repositories** → add
  `https://github.com/weirded/ha-outback-mate3`) and start it.
- The config flow now asks for a WebSocket URL instead of a UDP port. The
  default (`ws://local-outback-mate3:28099/ws`) matches a local add-on
  install on the same HA instance.
- Legacy 1.x config entries migrate automatically to 2.x; any previously
  custom UDP port on the integration side is discarded. Configure the UDP
  port in the add-on's options instead.
- Apache-2.0 → **MIT** license.
- **HACS support dropped.** `hacs.json` and HACS badges/instructions are
  gone. The add-on bundles the integration, so HACS isn't needed. If you
  installed 1.x through HACS, remove the HACS copy first so it doesn't
  fight the add-on-deployed 2.x copy.

### Added

- **Home Assistant add-on** (`outback_mate3_addon/`) with `host_network: true`,
  exposing a WebSocket at `/ws` (default TCP **28099**) with snapshot +
  event-stream semantics. The MATE3 parser + UDP listener now live here.
- **Hass.io auto-discovery**: the add-on announces itself to Supervisor on
  startup; HA surfaces a "Discovered: Outback MATE3" card with one-click Add.
- **Bundled integration auto-deploy**: the add-on drops the matching
  integration copy into `/config/custom_components/outback_mate3/` on startup
  (only when content changed, so it doesn't spam HA restarts).
- **MATE3 HTTP config poll**: every 5 min (configurable) the add-on pulls
  `http://<mate3>/CONFIG.xml` for firmware versions, nameplate, and every
  setpoint. Surfaces ~400 diagnostic sensors covering nameplate, charger
  setpoints, low/high battery cutoffs, grid-tie config, AC1/AC2 input config,
  stack mode, MPPT settings, AUX output, Relay, Diversion, PV Trigger,
  Nite Light, HVT, LGT, Grid Mode Schedules, full Advanced Generator Start
  block, and all three Grid_Use TOU profiles. All disabled-by-default.
- **Connection-health binary sensor** — `binary_sensor.mate3_system_receiving_data`
  flips off after 300 s without a UDP frame, so automations can notice when
  the MATE3 stops streaming (cable pulled, firmware destination-IP glitch,
  power cycle). See the B19 note below.
- **Reconnect with exponential backoff** (1 s → 30 s cap) when the
  integration's WebSocket drops; aiohttp protocol-level heartbeat catches
  silent network failures.
- **IP-address normalization** in the HTTP config poll — MATE3's
  triple-zero-padded format (`192.168.000.064`) gets converted to canonical
  dotted-quad (`192.168.0.64`).
- **Translated add-on options**: every option has a human-readable name +
  description in Supervisor's UI.
- **Connection-loss visibility** — `async_remove_config_entry_device` lets
  users delete stale MATE3 devices via HA's Delete Device button.
- **Matching add-on icon** (same artwork the integration had).

### Changed

- Entity unique IDs preserved across the migration — existing dashboards,
  automations, and Energy Dashboard configuration continue to work.
- Integration codebase shrank by ~400 lines as the UDP listener and MATE3
  parser moved into the add-on.
- Config-derived diagnostic entities are created only **after** the first
  successful CONFIG.xml poll — no more phantom "unavailable" entities when
  the MATE3's HTTP endpoint isn't reachable.
- Polling loops moved from INFO to DEBUG (only *changes* and *first-seen
  sources* log at INFO now). The standing `info`-level log stays readable.
- WebSocket default port moved from `8099` → `28099` to avoid the common
  8099 collision across other HA add-ons.

### Removed

- HA-OS-incompatibility warning from the README.
- **HACS support** (`hacs.json` + all HACS-related README content).

### Documentation

- README rewritten in the style of the other `weirded` HA add-ons, with an
  accurate "How it works" diagram showing both the add-on and the
  integration running inside Home Assistant, and a sensor list that reflects
  what 2.0 actually ships.
- MATE3 setup notes now call out that the installer code `141` is the
  factory default — use whatever was actually configured at your site.
- Troubleshooting: documented the MATE3 firmware quirk where saved
  "Destination IP" values only apply after a full power cycle.

---

## Pre-2.0 history

The 1.x integration was a single custom component that bound a UDP socket
inside the HA core container. It worked on Supervised installs but not on
HA OS. All 1.x work is frozen; 2.0 supersedes it.
