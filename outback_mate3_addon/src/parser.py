"""Pure parser for Outback MATE3 UDP streaming frames.

A MATE3 frame looks like:

    [MACHI-MACLO]<ID,TYPE,v2,v3,...><ID,TYPE,v2,v3,...>...

where:
  - ``MACHI`` / ``MACLO`` are 6-hex-char halves of the MATE3's 12-char device ID
  - Each ``<...>`` block is one device; ``TYPE`` = 6 (Radian inverter),
    5 (FXR/VFXR inverter, Radian layout), 2 (FX-family inverter, 14-field
    layout), 4 (FLEXnet DC) or 3 (charge controller)
  - Non-telemetry UDP traffic on the same port (filesystem / HTTP log lines) is
    silently ignored by returning an empty list when the MAC pattern doesn't match.

This module has no Home Assistant dependencies. It is consumed by both the
add-on (which owns the UDP socket) and the integration test suite.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any

_LOGGER = logging.getLogger(__name__)

MAC_PATTERN = re.compile(r"\[([0-9A-F]{6})-([0-9A-F]{6})\]")
_FRAME_SPLIT = re.compile(r"]<|><|>")
# A valid device block starts with the port-ID digits followed by a comma —
# e.g. `01,6,...` (port 1) or `10,3,...` (port 10). This rejects empty
# trailing fragments from _FRAME_SPLIT without hard-coding a leading digit
# (which would silently drop any port >= 10).
_DEVICE_BLOCK = re.compile(r"^\d+,\d+")

KIND_INVERTER = "inverter"
KIND_CHARGE_CONTROLLER = "charge_controller"
KIND_FNDC = "fndc"

_INVERTER_MODE = {
    0: "off",
    1: "search",
    2: "inverting",
    3: "charging",
    4: "silent",
    5: "floating",
    6: "equalizing",
    7: "charger-off",
    8: "charger-off",
    9: "selling",
    10: "pass-through",
    11: "slave-on",
    12: "slave-off",
    14: "offsetting",
    90: "inverter-error",
    91: "ags-error",
    92: "comm-error",
}

_AC_MODE = {0: "no-ac", 1: "ac-drop", 2: "ac-use"}

_CHARGE_MODE = {0: "silent", 1: "float", 2: "bulk", 3: "absorb", 4: "eq"}


@dataclass(frozen=True)
class DeviceUpdate:
    """One device's parsed state from a single UDP frame."""

    mac: str
    kind: str
    index: int
    state: dict[str, Any] = field(default_factory=dict)


def parse_frame(data: bytes, remote_ip: str) -> list[DeviceUpdate]:
    """Parse one MATE3 UDP datagram. Returns updates for each device in the frame.

    Returns an empty list when the payload isn't a telemetry frame (for example,
    MATE3 broadcasts filesystem/HTTP log lines on the same port).
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        _LOGGER.debug("Non-UTF-8 payload from %s; ignoring", remote_ip)
        return []

    match = MAC_PATTERN.match(text)
    if not match:
        return []

    mac = match.group(1) + match.group(2)
    _, *blocks = _FRAME_SPLIT.split(text)
    blocks = [b for b in blocks if _DEVICE_BLOCK.match(b)]

    per_kind_count: dict[str, int] = {}
    updates: list[DeviceUpdate] = []

    for block in blocks:
        values = block.split(",")
        if len(values) < 2:
            continue
        try:
            device_type = int(values[1])
        except ValueError:
            _LOGGER.debug("Unparseable device block from %s: %r", remote_ip, block)
            continue

        parser = _PARSERS.get(device_type)
        if parser is None:
            _LOGGER.debug("Unknown device type %d from %s", device_type, remote_ip)
            continue
        kind, parse = parser

        # Index per entity kind (not per raw device type) so Radian (6) and
        # FXR (5) inverters on one MATE3 never collide on the same index.
        # Counted before parsing so a malformed block keeps later devices
        # of the same kind on their usual index.
        index = per_kind_count.get(kind, 0) + 1
        per_kind_count[kind] = index

        try:
            state = parse(values)
        except (IndexError, ValueError) as exc:
            _LOGGER.warning("Failed to parse device block %r: %s", block, exc)
            continue
        updates.append(DeviceUpdate(mac, kind, index, state))

    return updates


def _parse_inverter(values: list[str], *, scale_120v: bool = True) -> dict[str, Any]:
    """Parse an inverter block: Radian (device type 6) or FXR/VFXR (type 5).

    Both use the same 21-field layout. Radian reports per-leg voltages on a
    120 V scale, doubled here when the reading indicates 240 V hardware. FXR
    blocks already report the real voltage (e.g. ~230 V on export VFXR
    models, where the L2 fields carry the 230 V leg), so they skip scaling.
    """
    ac_factor = 2.0 if scale_120v and float(values[6]) > 150.0 else 1.0

    l1_inverter_current = float(values[2])
    l1_charger_current = float(values[3])
    l1_buy_current = float(values[4])
    l1_sell_current = float(values[5])
    l1_ac_input_voltage = float(values[6]) * ac_factor
    l1_ac_output_voltage = float(values[8]) * ac_factor

    l2_inverter_current = float(values[2 + 7])
    l2_charger_current = float(values[3 + 7])
    l2_buy_current = float(values[4 + 7])
    l2_sell_current = float(values[5 + 7])
    l2_ac_input_voltage = float(values[6 + 7]) * ac_factor
    l2_ac_output_voltage = float(values[8 + 7]) * ac_factor

    # Positive grid power = buying (consumption), negative = selling (production).
    l1_grid_power = (l1_buy_current * l1_ac_input_voltage) - (
        l1_sell_current * l1_ac_output_voltage
    )
    l2_grid_power = (l2_buy_current * l2_ac_input_voltage) - (
        l2_sell_current * l2_ac_output_voltage
    )

    l1_inverter_power = l1_inverter_current * l1_ac_output_voltage
    l1_charger_power = l1_charger_current * l1_ac_input_voltage
    l2_inverter_power = l2_inverter_current * l2_ac_output_voltage
    l2_charger_power = l2_charger_current * l2_ac_input_voltage

    state: dict[str, Any] = {
        "l1_inverter_current": l1_inverter_current,
        "l1_charger_current": l1_charger_current,
        "l1_buy_current": l1_buy_current,
        "l1_sell_current": l1_sell_current,
        "l1_ac_input_voltage": l1_ac_input_voltage,
        "l1_ac_output_voltage": l1_ac_output_voltage,
        "l1_grid_power": l1_grid_power,
        "l1_inverter_power": l1_inverter_power,
        "l1_charger_power": l1_charger_power,
        "l2_inverter_current": l2_inverter_current,
        "l2_charger_current": l2_charger_current,
        "l2_buy_current": l2_buy_current,
        "l2_sell_current": l2_sell_current,
        "l2_ac_input_voltage": l2_ac_input_voltage,
        "l2_ac_output_voltage": l2_ac_output_voltage,
        "l2_grid_power": l2_grid_power,
        "l2_inverter_power": l2_inverter_power,
        "l2_charger_power": l2_charger_power,
        "grid_power": l1_grid_power + l2_grid_power,
        "inverter_power": l1_inverter_power + l2_inverter_power,
        "charger_power": l1_charger_power + l2_charger_power,
        "inverter_current": l1_inverter_current + l2_inverter_current,
        "charger_current": l1_charger_current + l2_charger_current,
        "total_ac_input_voltage": l1_ac_input_voltage + l2_ac_input_voltage,
        "total_ac_output_voltage": l1_ac_output_voltage + l2_ac_output_voltage,
        # Radian battery voltage lands in the 20th CSV field as tenths of a volt;
        # the old values[12] read was L2 sell current (always 0 on the test system).
        "battery_voltage": float(values[19]) / 10.0,
    }

    state["inverter_mode"] = _INVERTER_MODE.get(int(values[16]), "unknown")
    state["ac_mode"] = _AC_MODE.get(int(values[18]), "unknown")
    # Bit 6 of the mode byte distinguishes grid from generator.
    state["grid_mode"] = "grid" if (int(values[20]) & (1 << 6)) else "generator"

    return state


def _parse_fx_inverter(values: list[str]) -> dict[str, Any]:
    """Parse an FX-family inverter block (device type 2): FX, VFX, GFX, GVFX, GFXR.

    (Other FXR/VFXR units report as device type 5 with the Radian layout.)

    These units stream the classic 14-field FX status layout rather than the
    21-field Radian layout. Captured from two GFXR3048 (230 V export) units:

        <01,2,03,00,00,000,232,00,02,000,00,528,025,000>
              [2][3][4] [5] [6] [7][8] [9][10][11][12][13]

    - values[2]: inverter current, A     - values[3]: charger current, A
    - values[4]: buy current, A          - values[5]: AC input voltage, V
    - values[6]: AC output voltage, V    - values[7]: sell current, A
    - values[8]: operating mode          - values[9]: error flags
    - values[10]: AC mode                - values[11]: battery V, tenths
    - values[12]: misc flags             - values[13]: warning flags

    Currents are whole amps. Voltages are already real values on 230 V units
    (232 V output alongside 812 W measured downstream at ~3.5 A, reported as
    3 A), so no 120 V scaling is applied. An FX has a single AC leg, so the
    L2 fields are zero and the totals equal L1. FX blocks carry no
    grid/generator flag, so grid_mode is None.
    """
    inverter_current = float(values[2])
    charger_current = float(values[3])
    buy_current = float(values[4])
    ac_input_voltage = float(values[5])
    ac_output_voltage = float(values[6])
    sell_current = float(values[7])

    # Positive grid power = buying (consumption), negative = selling (production).
    grid_power = (buy_current * ac_input_voltage) - (sell_current * ac_output_voltage)
    inverter_power = inverter_current * ac_output_voltage
    charger_power = charger_current * ac_input_voltage

    return {
        "l1_inverter_current": inverter_current,
        "l1_charger_current": charger_current,
        "l1_buy_current": buy_current,
        "l1_sell_current": sell_current,
        "l1_ac_input_voltage": ac_input_voltage,
        "l1_ac_output_voltage": ac_output_voltage,
        "l1_grid_power": grid_power,
        "l1_inverter_power": inverter_power,
        "l1_charger_power": charger_power,
        "l2_inverter_current": 0.0,
        "l2_charger_current": 0.0,
        "l2_buy_current": 0.0,
        "l2_sell_current": 0.0,
        "l2_ac_input_voltage": 0.0,
        "l2_ac_output_voltage": 0.0,
        "l2_grid_power": 0.0,
        "l2_inverter_power": 0.0,
        "l2_charger_power": 0.0,
        "grid_power": grid_power,
        "inverter_power": inverter_power,
        "charger_power": charger_power,
        "inverter_current": inverter_current,
        "charger_current": charger_current,
        "total_ac_input_voltage": ac_input_voltage,
        "total_ac_output_voltage": ac_output_voltage,
        "battery_voltage": float(values[11]) / 10.0,
        "inverter_mode": _INVERTER_MODE.get(int(values[8]), "unknown"),
        "ac_mode": _AC_MODE.get(int(values[10]), "unknown"),
        "grid_mode": None,
    }


def _parse_charge_controller(values: list[str]) -> dict[str, Any]:
    pv_current = float(values[4])
    pv_voltage = float(values[5])
    output_current = float(values[3])
    # Battery voltage is sent as integer tenths of a volt.
    battery_voltage = float(values[11]) / 10.0

    return {
        "pv_current": pv_current,
        "pv_voltage": pv_voltage,
        "output_current": output_current,
        "output_power": output_current * battery_voltage,
        "pv_power": pv_current * pv_voltage,
        "battery_voltage": battery_voltage,
        # F2: values[13] is always `00` in captured frames; kwh_today actually
        # lives at values[6] as integer tenths of a kWh (e.g. `194` → 19.4 kWh).
        # Verified against hass-4 web UI (web shows 3.6 / 1.9 kWh; values[6]
        # = 036 / 019) and against battery-voltage x daily-Ah on the t00
        # fixture (19.4 kWh / 53.4 V ≈ 363 Ah ≈ values[12] = 0364 Ah).
        "kwh_today": float(values[6]) / 10.0,
        # F3: values[12] is the MATE3 "Daily Ah" reading — 4-digit integer
        # Amp-hours produced since midnight. Resets daily alongside kwh_today.
        "daily_ah": float(values[12]),
        "charge_mode": _CHARGE_MODE.get(int(values[10]), "unknown"),
    }


def _parse_fndc(values: list[str]) -> dict[str, Any]:
    """Parse a FlexNet DC (type 4) block.

    Field mapping was reverse-engineered from live captures against a real
    FNDC on port 10, cross-checked against the MATE3's own front-panel
    display, and confirmed against OutBack's official "Mate Serial
    Communications Guide" (Rev 4.04, 2008) FLEXnet DC status page spec --
    the UDP block mirrors that page's field layout 1:1, minus the leading
    port/type prefix:

        <10,4,0094,0141,0146,04,00282,533,054,000,08,08>
             ^^^^ ^^^^ ^^^^          ^^^ ^^^         ^^
             [2]  [3]  [4]           [7] [8]         [10]

    - values[2..4]: Shunt A/B/C current MAGNITUDE, tenths of an amp. Sign is
      NOT encoded here -- the serial spec confirms shunt currents are always
      sent unsigned; direction lives entirely in the status-flags byte.
    - values[7]: battery voltage, tenths of a volt.
    - values[8]: State of Charge, plain integer percent. CONFIRMED against
      the MATE3's own front-panel Battery Status display.
    - values[10]: Status Flags byte (spec pg. 18, Figure 14). Bits 4/5/6
      (decimal values 8/16/32) mean "Shunt A/B/C values are negative"
      respectively. CONFIRMED: our own captures consistently show bit 4 set
      (value 8) exactly when the MATE3's own display shows Channel A as
      negative, and clear when it doesn't.

    values[5] (extra data identifier), values[6] (extra data), values[9]
    (shunt enable flags), and values[11] (battery temperature, spec pg. 18:
    reported value - 10 = actual Celsius) are documented by the spec but not
    currently surfaced as entities.
    """
    shunt_a = float(values[2]) / 10.0
    shunt_b = float(values[3]) / 10.0
    shunt_c = float(values[4]) / 10.0

    status_flags = int(values[10])
    if status_flags & 0x08:  # bit 4: Shunt A values are negative
        shunt_a = -shunt_a
    if status_flags & 0x10:  # bit 5: Shunt B values are negative
        shunt_b = -shunt_b
    if status_flags & 0x20:  # bit 6: Shunt C values are negative
        shunt_c = -shunt_c

    return {
        "shunt_a_current": shunt_a,
        "shunt_b_current": shunt_b,
        "shunt_c_current": shunt_c,
        "battery_voltage": float(values[7]) / 10.0,
        "soc": float(values[8]),
    }


# MATE3 device type code -> (entity kind, block parser).
_PARSERS: dict[int, tuple[str, Callable[[list[str]], dict[str, Any]]]] = {
    6: (KIND_INVERTER, _parse_inverter),
    5: (KIND_INVERTER, partial(_parse_inverter, scale_120v=False)),
    2: (KIND_INVERTER, _parse_fx_inverter),
    3: (KIND_CHARGE_CONTROLLER, _parse_charge_controller),
    4: (KIND_FNDC, _parse_fndc),
}
