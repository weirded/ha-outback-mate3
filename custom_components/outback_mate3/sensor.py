"""Live UDP-derived sensors for the Outback MATE3 integration.

Config-derived diagnostic entities (400+ firmware/setpoint/nameplate
values from the HTTP CONFIG.xml poll) live in ``sensor_config.py``.
"""

from __future__ import annotations

import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MateConfigEntry, OutbackMate3
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Maps wire-format unit strings (from entity_schema) to HA enum constants.
# Unknown units pass through as plain strings (e.g. "Ah", "%", "min", "h",
# "kW", "d") — HA accepts them and they display correctly.
_UNIT_MAP = {
    "V": UnitOfElectricPotential.VOLT,
    "A": UnitOfElectricCurrent.AMPERE,
    "W": UnitOfPower.WATT,
    "kWh": UnitOfEnergy.KILO_WATT_HOUR,
}


def _to_device_class(s: str | None) -> SensorDeviceClass | None:
    return SensorDeviceClass(s) if s else None


def _to_state_class(s: str | None) -> SensorStateClass | None:
    return SensorStateClass(s) if s else None


def _to_unit(s: str | None):
    if s is None:
        return None
    return _UNIT_MAP.get(s, s)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: MateConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Outback MATE3 sensors."""
    mate3 = config_entry.runtime_data
    _LOGGER.debug("Setting up sensors for Outback MATE3")

    # Store the callback for adding entities later when devices are discovered
    mate3.set_add_entities_callback(async_add_entities)


def create_device_entities(mate3: OutbackMate3, mac_address: str) -> list[SensorEntity]:
    """Create entities for all devices."""
    entities: list[SensorEntity] = []

    # Create system sensors first
    _LOGGER.debug("Creating system sensors for MAC %s", mac_address)

    # Add power sensors for energy monitoring (as system sensors)
    power_sensors = [
        ("From Grid", "from_grid"),  # Positive for consumption, negative for production
        ("Solar Production", "solar_production"),  # Always positive (production)
        ("From Battery", "from_battery"),  # Positive for discharge, negative for charge
        ("To Loads", "to_loads"),  # Sum of From Grid and From Battery
    ]

    for name, key in power_sensors:
        entities.append(
            OutbackSystemSensor(
                mate3=mate3,
                mac_address=mac_address,
                device_id=0,
                sensor_type=key,
                name=name,
                device_class=SensorDeviceClass.POWER,
                unit=UnitOfPower.WATT,
            )
        )

    # Add battery voltage sensor
    entities.append(
        OutbackSystemSensor(
            mate3=mate3,
            mac_address=mac_address,
            device_id=0,
            sensor_type="battery_voltage",
            name="Battery Voltage",
            device_class=SensorDeviceClass.VOLTAGE,
            unit=UnitOfElectricPotential.VOLT,
        )
    )

    # Add battery SOC sensor (sourced from FNDC, if present)
    entities.append(
        OutbackSystemSensor(
            mate3=mate3,
            mac_address=mac_address,
            device_id=0,
            sensor_type="battery_soc",
            name="Battery SOC",
            device_class=SensorDeviceClass.BATTERY,
            unit=PERCENTAGE,
        )
    )

    # Add energy sensor for solar production
    entities.append(
        OutbackSystemSensor(
            mate3=mate3,
            mac_address=mac_address,
            device_id=0,
            sensor_type="solar_production_energy",
            name="Solar Production Energy",
            device_class=SensorDeviceClass.ENERGY,
            unit=UnitOfEnergy.KILO_WATT_HOUR,
        )
    )

    mate3.discovered_devices.add(f"combined_{mac_address}")

    # Add inverter sensors. Use .get() because this function fires on the
    # first UDP device seen for a MAC — which might be either the inverter
    # or the charge controller depending on which arrived first; the other
    # dict may not yet have an entry for this MAC.
    inverter_specs = mate3.entity_schema.get("inverter", [])
    for device_id, _inverter in mate3.inverters.get(mac_address, {}).items():
        _LOGGER.debug("Creating sensors for inverter %d from MAC %s", device_id, mac_address)
        for spec in inverter_specs:
            entities.append(
                OutbackInverterSensor(
                    mate3,
                    mac_address,
                    device_id,
                    spec["key"],
                    spec["name"],
                    _to_device_class(spec.get("device_class")),
                    _to_unit(spec.get("unit")),
                    state_class=_to_state_class(spec.get("state_class")),
                )
            )

    # Add charge controller sensors (see note above — mac may not be in this dict yet).
    cc_specs = mate3.entity_schema.get("charge_controller", [])
    for device_id, _charge_controller in mate3.charge_controllers.get(mac_address, {}).items():
        _LOGGER.debug(
            "Creating sensors for charge controller %d from MAC %s", device_id, mac_address
        )
        for spec in cc_specs:
            entities.append(
                OutbackChargeControllerSensor(
                    mate3,
                    mac_address,
                    device_id,
                    spec["key"],
                    spec["name"],
                    _to_device_class(spec.get("device_class")),
                    _to_unit(spec.get("unit")),
                    state_class=_to_state_class(spec.get("state_class")),
                )
            )

    # Add FNDC sensors (see note above -- mac may not be in this dict yet).
    fndc_specs = mate3.entity_schema.get("fndc", [])
    for device_id, _fndc in mate3.fndcs.get(mac_address, {}).items():
        _LOGGER.debug("Creating sensors for FNDC %d from MAC %s", device_id, mac_address)
        for spec in fndc_specs:
            entities.append(
                OutbackFndcSensor(
                    mate3,
                    mac_address,
                    device_id,
                    spec["key"],
                    spec["name"],
                    _to_device_class(spec.get("device_class")),
                    _to_unit(spec.get("unit")),
                    state_class=_to_state_class(spec.get("state_class")),
                )
            )

    # This function runs again for every newly discovered device, and each run
    # rebuilds the entities of every device seen so far. Only hand HA the ones
    # it hasn't been given yet; otherwise every repeat is rejected with
    # "does not generate unique IDs". The set lives on the coordinator, so it
    # starts empty on each setup/reload, as it should.
    created = mate3.created_unique_ids
    entities = [e for e in entities if e.unique_id not in created]
    created.update(e.unique_id for e in entities if e.unique_id is not None)

    _LOGGER.debug("Created %d entities for MAC %s", len(entities), mac_address)
    return entities


class OutbackBaseSensor(CoordinatorEntity[OutbackMate3], SensorEntity):
    """Base class for Outback sensors."""

    def __init__(
        self,
        mate3: OutbackMate3,
        mac_address: str,
        device_id: int,
        sensor_type: str,
        name: str,
        device_class: SensorDeviceClass | None = None,
        unit: str | None = None,
        state_class: SensorStateClass | None = None,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(mate3)
        self._mate3 = mate3
        self._mac_address = mac_address
        self._device_id = device_id
        self._sensor_type = sensor_type

        # Create entity_id friendly MAC (replace dots with underscores)
        mac_id = mac_address.replace(".", "_").lower()

        # Gold-tier entity-translations: display name resolves from
        # `entity.sensor.<sensor_type>.name` in strings.json, not a hardcoded
        # English string. `name` is no longer read at runtime; it lives on at
        # call sites as a readable label next to each sensor_type and is the
        # canonical source for strings.json + translations/en.json.
        self._attr_has_entity_name = True
        self._attr_translation_key = sensor_type

        device_type = self._get_device_type()
        if device_type == "system":
            device_name = "Outback System"
            self.entity_id = f"sensor.mate3_system_{sensor_type}"
        else:
            device_name = f"Outback {device_type.replace('_', ' ').title()} {device_id}"
            self.entity_id = f"sensor.mate3_{mac_id}_{device_type}_{device_id}_{sensor_type}"

        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        # ENUM sensors return strings, so they must not carry a numeric state_class.
        # Energy counters (kwh_today) reset to 0 at midnight — the HA Energy dashboard
        # needs TOTAL_INCREASING to treat the daily reset as a counter rollover and
        # integrate correctly. Daily-Ah (F3) is the same shape but no matching HA
        # device_class exists, so callers pass state_class explicitly. Everything
        # else is an instantaneous measurement.
        if state_class is not None:
            self._attr_state_class = state_class
        elif device_class == SensorDeviceClass.ENUM:
            self._attr_state_class = None
        elif device_class == SensorDeviceClass.ENERGY:
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        else:
            self._attr_state_class = SensorStateClass.MEASUREMENT

        # Set unique ID based on device type
        if device_type == "system":
            self._attr_unique_id = f"{DOMAIN}_system_{sensor_type}"
        else:
            self._attr_unique_id = f"{DOMAIN}_{mac_address}_{device_type}_{device_id}_{sensor_type}"

        # Set up device info
        if device_type == "system":
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "system")},
                name=device_name,
                manufacturer="Outback Power",
                model="System",
            )
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{device_type}_{mac_address}_{device_id}")},
                name=device_name,
                manufacturer="Outback Power",
                model=device_type.replace("_", " ").title(),
            )

    def _get_device_type(self) -> str:
        """Return the type of device."""
        raise NotImplementedError


class OutbackSystemSensor(OutbackBaseSensor):
    """Representation of an Outback system-wide sensor."""

    @property
    def native_value(self) -> float | None:
        """Return the state of the sensor."""
        # A kind of device may not have reported yet (inverters and charge
        # controllers arrive one by one), or may not exist at all on this
        # system. Report "unknown" rather than raising KeyError or a fake 0,
        # which would look like a real reading (and a meter reset for energy).
        inverters = self._mate3.inverters.get(self._mac_address, {})
        charge_controllers = self._mate3.charge_controllers.get(self._mac_address, {})
        if self._sensor_type in ("from_grid", "from_battery", "to_loads") and not inverters:
            return None
        if (
            self._sensor_type in ("solar_production", "solar_production_energy")
            and not charge_controllers
        ):
            return None
        if self._sensor_type == "from_grid":
            # Sum up L1 and L2 grid power from all inverters
            total_power = 0
            for inv in inverters.values():
                total_power += inv.get("l1_grid_power", 0) + inv.get("l2_grid_power", 0)
            return round(total_power)
        elif self._sensor_type == "solar_production":
            # Sum up all charge controller output power
            total_power = 0
            for cc in charge_controllers.values():
                total_power += cc.get("output_power", 0)
            return round(total_power)
        elif self._sensor_type == "from_battery":
            # Sum up L1 and L2 inverter/charger power from all inverters
            total_power = 0
            for inv in inverters.values():
                # Add up both L1 and L2 powers
                inverter_power = inv.get("l1_inverter_power", 0) + inv.get("l2_inverter_power", 0)
                charger_power = inv.get("l1_charger_power", 0) + inv.get("l2_charger_power", 0)
                total_power += inverter_power - charger_power
            return round(total_power)
        elif self._sensor_type == "to_loads":
            # Sum up From Grid and From Battery
            grid_power = 0
            battery_power = 0
            for inv in inverters.values():
                # Add up both L1 and L2 grid powers
                grid_power += inv.get("l1_grid_power", 0) + inv.get("l2_grid_power", 0)
                # Add up both L1 and L2 inverter/charger powers
                inverter_power = inv.get("l1_inverter_power", 0) + inv.get("l2_inverter_power", 0)
                charger_power = inv.get("l1_charger_power", 0) + inv.get("l2_charger_power", 0)
                battery_power += inverter_power - charger_power
            return round(grid_power + battery_power)
        elif self._sensor_type == "solar_production_energy":
            # Sum up daily kWh from all charge controllers
            total_production = 0
            for cc in charge_controllers.values():
                if "kwh_today" in cc:
                    total_production += cc["kwh_today"]
            return total_production
        elif self._sensor_type == "battery_voltage":
            # Calculate average battery voltage from charge controllers only
            voltages = []
            for cc in charge_controllers.values():
                if "battery_voltage" in cc:
                    voltages.append(cc["battery_voltage"])
            if voltages:
                return float(sum(voltages) / len(voltages))
        elif self._sensor_type == "battery_soc":
            socs = []
            for fndc in self._mate3.fndcs.get(self._mac_address, {}).values():
                if "soc" in fndc:
                    socs.append(fndc["soc"])
            if socs:
                return float(sum(socs) / len(socs))
        return None

    @property
    def available(self) -> bool:
        """Battery SOC needs an FNDC; every other rollup is always available."""
        if self._sensor_type == "battery_soc":
            return bool(self._mate3.fndcs.get(self._mac_address))
        return super().available

    def _get_device_type(self) -> str:
        """Return the type of device."""
        return "system"


class OutbackInverterSensor(OutbackBaseSensor):
    """Representation of an Outback inverter sensor."""

    def _get_device_type(self) -> str:
        """Get the device type string."""
        return "inverter"

    @property
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        if (
            self._mac_address in self._mate3.inverters
            and self._device_id in self._mate3.inverters[self._mac_address]
        ):
            value = self._mate3.inverters[self._mac_address][self._device_id].get(self._sensor_type)
            _LOGGER.debug(
                "Inverter sensor %s for device %d from MAC %s value: %s",
                self._sensor_type,
                self._device_id,
                self._mac_address,
                value,
            )
            return value
        return None

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return (
            self._mac_address in self._mate3.inverters
            and self._device_id in self._mate3.inverters[self._mac_address]
            and self._sensor_type in self._mate3.inverters[self._mac_address][self._device_id]
        )


class OutbackChargeControllerSensor(OutbackBaseSensor):
    """Representation of an Outback charge controller sensor."""

    def _get_device_type(self) -> str:
        """Get the device type string."""
        return "charge_controller"

    @property
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        if (
            self._mac_address in self._mate3.charge_controllers
            and self._device_id in self._mate3.charge_controllers[self._mac_address]
        ):
            value = self._mate3.charge_controllers[self._mac_address][self._device_id].get(
                self._sensor_type
            )
            _LOGGER.debug(
                "Charge controller sensor %s for device %d from MAC %s value: %s",
                self._sensor_type,
                self._device_id,
                self._mac_address,
                value,
            )
            return value
        return None

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return (
            self._mac_address in self._mate3.charge_controllers
            and self._device_id in self._mate3.charge_controllers[self._mac_address]
            and self._sensor_type
            in self._mate3.charge_controllers[self._mac_address][self._device_id]
        )


class OutbackFndcSensor(OutbackBaseSensor):
    """Representation of an Outback FlexNet DC sensor."""

    def _get_device_type(self) -> str:
        """Get the device type string."""
        return "fndc"

    @property
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        if (
            self._mac_address in self._mate3.fndcs
            and self._device_id in self._mate3.fndcs[self._mac_address]
        ):
            value = self._mate3.fndcs[self._mac_address][self._device_id].get(self._sensor_type)
            _LOGGER.debug(
                "FNDC sensor %s for device %d from MAC %s value: %s",
                self._sensor_type,
                self._device_id,
                self._mac_address,
                value,
            )
            return value
        return None

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return (
            self._mac_address in self._mate3.fndcs
            and self._device_id in self._mate3.fndcs[self._mac_address]
            and self._sensor_type in self._mate3.fndcs[self._mac_address][self._device_id]
        )
