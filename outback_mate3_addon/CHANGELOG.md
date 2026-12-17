# Changelog

The add-on and its bundled integration share a single version number; see
the top-level [`CHANGELOG.md`](../CHANGELOG.md) for the combined history.

## 2.4.1 — 2026-12-17

- Base image updated to the Home Assistant `3.12-alpine3.22` base (Alpine
  3.22), fixing libexpat CVE-2025-59375 (a crafted XML document could
  exhaust memory). The bundled integration code is unchanged.

## 2.4.0 — 2026-12-12

- The bundled integration names devices without the "Outback" prefix
  ("Charge Controller 1", "Inverter 1", "System"). Entity IDs are unchanged.

## 2.3.1 — 2026-12-04

- CONFIG.xml polling retries a truncated document (the MATE3 serves a
  partial file while rewriting it) up to four times, two seconds apart,
  and only warns if every attempt is incomplete.

## 2.3.0 — 2026-12-04

- **FX-family inverter support.** Device type 2 inverters (FX, VFX, GFX,
  GVFX, GFXR) are parsed from the classic 14-field FX layout and reported
  with the same inverter fields as Radian/FXR, L2 zeroed.
- aiohttp 3.14.5.
- The bundled integration includes the 2.3.0 startup fixes (no duplicate
  unique-ID or "Error adding entity" errors).

## 2.2.0 — 2026-11-30

- **FLEXnet DC (FNDC) support.** FNDC battery monitors (MATE3 device type 4)
  are parsed and their state of charge, battery voltage and shunt currents are
  advertised to the integration as live sensors.
- **FXR / VFXR inverter support.** Device type 5 inverters are parsed with the
  Radian field layout, without the 120 V-scale voltage doubling, so 230 V
  export units report real voltages.
- **Stable device numbering.** Devices are numbered per kind, and a malformed
  block no longer shifts the numbering of later devices of the same kind.
- Debug logging now includes the full UDP frame.

## 2.1.0 — 2026-07-17

- **Reliable startup.** If the add-on couldn't refresh the bundled integration
  files in your config folder (for example, when those files were owned by a
  different user), it used to restart in a loop and never begin relaying
  telemetry. It now logs a clear warning and starts normally — the UDP→WS relay
  never depended on that refresh.
- **Corrected telemetry.** Per-inverter battery voltage now reads the real
  value instead of 0 V, and each charge controller now reports the energy it
  generated today (kWh) plus a new daily amp-hour (Ah) total.
- **Add-on owns the MATE3 schema.** The add-on now advertises the full set of
  sensors (names, units, states) to the integration over the WebSocket link, so
  the integration renders them generically and the two stay in lockstep. A
  protocol version is included so a mismatch surfaces as a Home Assistant Repair
  instead of silently mis-rendering.

## 2.0.0 — 2026-04-18

First release of the split architecture. The add-on owns the MATE3 UDP
listener (`host_network: true`, default port 57027) and the HTTP
`CONFIG.xml` poller, and exposes a WebSocket broadcast server at `/ws`
(default TCP port **28099**, chosen to avoid the common 8099 collision across
other HA add-ons).

Notable bits:

- Ships the matching Home Assistant integration bundled under
  `bundled_integration/outback_mate3/` and drops it into
  `/config/custom_components/outback_mate3/` on first start, so users only
  install the add-on.
- Announces itself to Supervisor for Hass.io auto-discovery.
- Per-MAC update throttle (default 30 s) keeps HA's recorder calm despite
  the MATE3's 1 Hz stream.
- CONFIG.xml poll surfaces firmware, nameplate, and every configured
  setpoint as diagnostic sensors (disabled-by-default on the HA side).
- Translated add-on options in Supervisor.
