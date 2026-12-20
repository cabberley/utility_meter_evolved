"""Tests for custom utility meter device classes."""

import pytest

from homeassistant.components.sensor import (
    ATTR_STATE_CLASS,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant, State

from custom_components.utility_meter_next_gen.const import (
    CONF_CREATE_CALCULATION_SENSOR,
    CONF_CRON_PATTERN,
    CONF_METER_DELTA_VALUES,
    CONF_METER_NET_CONSUMPTION,
    CONF_METER_OFFSET,
    CONF_METER_PERIODICALLY_RESETTING,
    CONF_METER_TYPE,
    CONF_SOURCE_CALC_MULTIPLIER,
    CONF_SOURCE_CALC_SENSOR,
    CONF_SOURCE_SENSOR,
    CONF_TARIFFS,
    DATA_TARIFF_SENSORS,
    DATA_UTILITY,
    DOMAIN,
)
from custom_components.utility_meter_next_gen.sensor import UtilityMeterSensor

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache_with_extra_data,
)


@pytest.mark.parametrize("net_consumption", [False, True])
@pytest.mark.parametrize("restored", [False, True])
@pytest.mark.parametrize(
    ("source_class", "meter_class", "unit"),
    [
        (SensorDeviceClass.ENERGY_STORAGE, SensorDeviceClass.ENERGY, "kWh"),
        (SensorDeviceClass.VOLUME_STORAGE, SensorDeviceClass.VOLUME, "m³"),
        (SensorDeviceClass.ENERGY, SensorDeviceClass.ENERGY, "kWh"),
        (SensorDeviceClass.WATER, SensorDeviceClass.WATER, "m³"),
        (None, SensorDeviceClass.ENERGY, "kWh"),
        (None, None, "items"),
    ],
)
async def test_meter_device_class(
    hass: HomeAssistant, net_consumption, restored, source_class, meter_class, unit
):
    """Meter totals use compatible classes on initialization and source updates."""
    options = {
        CONF_SOURCE_SENSOR: "sensor.source",
        CONF_SOURCE_CALC_SENSOR: None,
        CONF_SOURCE_CALC_MULTIPLIER: 1,
        CONF_CREATE_CALCULATION_SENSOR: False,
        CONF_CRON_PATTERN: None,
        CONF_METER_TYPE: "none",
        CONF_METER_OFFSET: {"days": 0, "hours": 0, "minutes": 0, "seconds": 0},
        CONF_METER_DELTA_VALUES: False,
        CONF_METER_NET_CONSUMPTION: net_consumption,
        CONF_METER_PERIODICALLY_RESETTING: True,
        CONF_TARIFFS: [],
    }
    attributes = {ATTR_UNIT_OF_MEASUREMENT: unit}
    if source_class is not None:
        attributes[ATTR_DEVICE_CLASS] = source_class
    hass.states.async_set("sensor.source", "100", attributes)
    await hass.async_start()
    if restored:
        mock_restore_cache_with_extra_data(
            hass,
            [
                (
                    State("sensor.meter", "0"),
                    {
                        "native_value": {
                            "__type": "<class 'decimal.Decimal'>",
                            "decimal_str": "0",
                        },
                        "native_unit_of_measurement": unit,
                        "last_reset": "2024-01-01T00:00:00+00:00",
                        "last_period": "0",
                        "last_valid_state": None,
                        "status": "collecting",
                        "input_device_class": source_class,
                    },
                )
            ],
        )
    entry = MockConfigEntry(domain=DOMAIN, options=options, title="Meter", version=8)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    meter = next(
        entity
        for entity in hass.data[DATA_UTILITY][entry.entry_id][DATA_TARIFF_SENSORS]
        if isinstance(entity, UtilityMeterSensor)
    )
    expected_state_class = (
        SensorStateClass.TOTAL if net_consumption else SensorStateClass.TOTAL_INCREASING
    )
    if restored:
        state = hass.states.get(meter.entity_id)
        assert state.attributes.get(ATTR_DEVICE_CLASS) == meter_class
        assert state.attributes[ATTR_STATE_CLASS] == expected_state_class

    for source_value in ("101", "102"):
        hass.states.async_set("sensor.source", source_value, attributes)
        await hass.async_block_till_done()
        state = hass.states.get(meter.entity_id)
        assert state.attributes.get(ATTR_DEVICE_CLASS) == meter_class
        assert state.attributes[ATTR_STATE_CLASS] == expected_state_class

    assert state.state == "2"

    hass.states.async_set(
        "sensor.source",
        "103",
        {
            ATTR_DEVICE_CLASS: SensorDeviceClass.ENERGY_STORAGE,
            ATTR_UNIT_OF_MEASUREMENT: "kWh",
        },
    )
    await hass.async_block_till_done()
    state = hass.states.get(meter.entity_id)
    assert state.attributes[ATTR_DEVICE_CLASS] == SensorDeviceClass.ENERGY
    assert state.attributes[ATTR_STATE_CLASS] == expected_state_class
    assert state.state == "3"
