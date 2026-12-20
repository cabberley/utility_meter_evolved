"""Tests for the device class of Utility Meter Next Gen sensors."""

import pytest

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    EVENT_HOMEASSISTANT_STARTED,
    UnitOfEnergy,
)
from homeassistant.core import HomeAssistant

from custom_components.utility_meter_next_gen.config_flow import (
    UtilityMeterEvolvedCustomConfigFlow,
)
from custom_components.utility_meter_next_gen.const import DOMAIN

from pytest_homeassistant_custom_component.common import MockConfigEntry

from .test_device_management import _options


@pytest.mark.parametrize(
    ("source_class", "unit", "expected_class"),
    [
        (SensorDeviceClass.ENERGY_STORAGE, UnitOfEnergy.KILO_WATT_HOUR, "energy"),
        (SensorDeviceClass.VOLUME_STORAGE, "L", "volume"),
        (SensorDeviceClass.ENERGY, UnitOfEnergy.KILO_WATT_HOUR, "energy"),
        (SensorDeviceClass.WATER, "L", "water"),
    ],
)
async def test_storage_device_classes_are_not_kept_on_the_meter(
    hass: HomeAssistant,
    source_class: SensorDeviceClass,
    unit: str,
    expected_class: str,
) -> None:
    """A meter total cannot use energy_storage or volume_storage."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        options=_options("sensor.source"),
        title="Meter",
        version=UtilityMeterEvolvedCustomConfigFlow.VERSION,
        minor_version=UtilityMeterEvolvedCustomConfigFlow.MINOR_VERSION,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()

    hass.states.async_set(
        "sensor.source",
        "2",
        {ATTR_DEVICE_CLASS: source_class, ATTR_UNIT_OF_MEASUREMENT: unit},
    )
    await hass.async_block_till_done()

    state = hass.states.get("sensor.meter")
    assert state is not None
    assert state.attributes[ATTR_DEVICE_CLASS] == expected_class
