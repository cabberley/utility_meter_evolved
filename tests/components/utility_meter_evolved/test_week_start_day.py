"""Tests for configurable weekly meter start days."""

from asyncio import CancelledError
from threading import get_ident
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from homeassistant.core import HomeAssistant

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.utility_meter_next_gen.const import (
    CONF_CONFIG_CALIBRATE_CALC_VALUE,
    CONF_CONFIG_CALIBRATE_VALUE,
    CONF_CREATE_CALCULATION_SENSOR,
    CONF_CRON_PATTERN,
    CONF_METER,
    CONF_METER_DELTA_VALUES,
    CONF_METER_NET_CONSUMPTION,
    CONF_METER_OFFSET,
    CONF_METER_PERIODICALLY_RESETTING,
    CONF_METER_TYPE,
    CONF_SENSOR_ALWAYS_AVAILABLE,
    CONF_SOURCE_CALC_MULTIPLIER,
    CONF_SOURCE_CALC_SENSOR,
    CONF_SOURCE_SENSOR,
    CONF_TARIFF_ENTITY,
    CONF_TARIFF,
    CONF_TARIFFS,
    CONF_WEEK_START_DAY,
    DATA_TARIFF_SENSORS,
    DATA_UTILITY,
    DOMAIN,
    WEEKLY,
)
from custom_components.utility_meter_next_gen.sensor import (
    _build_predefined_cron_pattern,
    _resolve_week_start_day,
    async_setup_entry,
    async_setup_platform,
)


@pytest.mark.parametrize(
    ("configured_day", "language", "country", "expected"),
    [
        ("default", "en", "US", 0),
        ("default", "en", "GB", 1),
        ("default", "de", "DE", 1),
        ("sunday", "de", "DE", 0),
        ("monday", "en", "US", 1),
    ],
)
def test_resolve_week_start_day(
    configured_day: str, language: str, country: str, expected: int
) -> None:
    """Resolve explicit overrides or the locale's first weekday."""
    assert _resolve_week_start_day(configured_day, language, country) == expected


@pytest.mark.parametrize("setup_kind", ["entry", "platform"])
@pytest.mark.parametrize(
    ("configured_day", "country", "expected"),
    [
        ("default", "US", 0),
        ("default", "GB", 1),
        ("sunday", "GB", 0),
        ("monday", "US", 1),
    ],
)
async def test_setup_resolves_week_start_in_executor(
    hass: HomeAssistant,
    setup_kind: str,
    configured_day: str,
    country: str,
    expected: int,
) -> None:
    """Both setup paths resolve locale data outside the event-loop thread."""
    hass.config.language = "en"
    hass.config.country = country
    event_loop_thread = get_ident()
    options = {
        CONF_SOURCE_SENSOR: "sensor.energy",
        CONF_SOURCE_CALC_SENSOR: None,
        CONF_SOURCE_CALC_MULTIPLIER: 1,
        CONF_CONFIG_CALIBRATE_VALUE: 0,
        CONF_CONFIG_CALIBRATE_CALC_VALUE: 0,
        CONF_CREATE_CALCULATION_SENSOR: False,
        CONF_CRON_PATTERN: None,
        CONF_METER_TYPE: WEEKLY,
        CONF_METER_OFFSET: {"days": 0, "hours": 0, "minutes": 0},
        CONF_METER_DELTA_VALUES: False,
        CONF_METER_NET_CONSUMPTION: False,
        CONF_METER_PERIODICALLY_RESETTING: True,
        CONF_SENSOR_ALWAYS_AVAILABLE: False,
        CONF_TARIFFS: [],
        CONF_WEEK_START_DAY: configured_day,
    }
    entry = MockConfigEntry(domain=DOMAIN, title="Energy meter", options=options)
    hass.data[DATA_UTILITY] = {
        entry.entry_id: {
            **options,
            CONF_TARIFF_ENTITY: None,
            DATA_TARIFF_SENSORS: [],
        }
    }
    resolver = MagicMock(wraps=_resolve_week_start_day)

    def resolve(configured_day, language, country):
        """Verify the full resolver runs in a worker thread."""
        assert get_ident() != event_loop_thread
        return resolver(configured_day, language, country)

    platform = MagicMock()
    platform.async_add_entities = AsyncMock()
    with (
        patch(
            "custom_components.utility_meter_next_gen.sensor._resolve_week_start_day",
            new=resolve,
        ),
        patch(
            "custom_components.utility_meter_next_gen.sensor.UtilityMeterSensor"
        ) as meter_sensor,
        patch(
            "custom_components.utility_meter_next_gen.sensor.async_entity_id_to_device",
            return_value=None,
        ),
        patch(
            "custom_components.utility_meter_next_gen.sensor.entity_platform.async_get_current_platform",
            return_value=platform,
        ),
    ):
        if setup_kind == "entry":
            await async_setup_entry(hass, entry, MagicMock())
        else:
            await async_setup_platform(
                hass,
                {},
                MagicMock(),
                {entry.entry_id: {**options, CONF_METER: entry.entry_id}},
            )
            configured_day = "default"
            expected = 0 if country == "US" else 1

    resolver.assert_called_once_with(configured_day, "en", country)
    assert meter_sensor.call_args.kwargs["week_start_day"] == expected


@pytest.mark.parametrize("error_type", [RuntimeError, CancelledError])
async def test_platform_stages_tariff_sensors_until_locale_resolution_succeeds(
    hass: HomeAssistant, error_type: type[BaseException]
) -> None:
    """Failed setup leaves shared tariff sensors unchanged and can be retried."""
    options = {
        CONF_SOURCE_SENSOR: "sensor.energy",
        CONF_SOURCE_CALC_SENSOR: None,
        CONF_SOURCE_CALC_MULTIPLIER: 1,
        CONF_CONFIG_CALIBRATE_VALUE: 0,
        CONF_CONFIG_CALIBRATE_CALC_VALUE: 0,
        CONF_METER_TYPE: WEEKLY,
        CONF_METER_OFFSET: {"days": 0, "hours": 0, "minutes": 0},
        CONF_METER_DELTA_VALUES: False,
        CONF_METER_NET_CONSUMPTION: False,
        CONF_METER_PERIODICALLY_RESETTING: True,
        CONF_SENSOR_ALWAYS_AVAILABLE: False,
    }
    existing_sensor = MagicMock()
    hass.data[DATA_UTILITY] = {
        "energy": {**options, DATA_TARIFF_SENSORS: [existing_sensor]},
        "other_energy": {**options, DATA_TARIFF_SENSORS: []},
    }
    discovery_info = {
        "peak": {**options, CONF_METER: "energy", CONF_TARIFF: "peak"},
        "offpeak": {**options, CONF_METER: "energy", CONF_TARIFF: "offpeak"},
        "other": {**options, CONF_METER: "other_energy"},
    }
    add_entities = MagicMock()
    platform = MagicMock()
    with (
        patch.object(hass, "async_add_executor_job", new_callable=AsyncMock) as resolve,
        patch(
            "custom_components.utility_meter_next_gen.sensor.UtilityMeterSensor"
        ) as meter_sensor,
        patch(
            "custom_components.utility_meter_next_gen.sensor.entity_platform.async_get_current_platform",
            return_value=platform,
        ),
    ):
        resolve.side_effect = [1, error_type()]
        with pytest.raises(error_type):
            await async_setup_platform(hass, {}, add_entities, discovery_info)

        assert meter_sensor.call_count == 1
        assert hass.data[DATA_UTILITY]["energy"][DATA_TARIFF_SENSORS] == [
            existing_sensor
        ]
        assert hass.data[DATA_UTILITY]["other_energy"][DATA_TARIFF_SENSORS] == []
        add_entities.assert_not_called()
        platform.async_register_entity_service.assert_not_called()

        sensors = [MagicMock(), MagicMock(), MagicMock()]
        meter_sensor.side_effect = sensors
        resolve.side_effect = None
        resolve.return_value = 1
        await async_setup_platform(hass, {}, add_entities, discovery_info)

    add_entities.assert_called_once_with(sensors)
    assert hass.data[DATA_UTILITY]["energy"][DATA_TARIFF_SENSORS] == [
        existing_sensor,
        *sensors[:2],
    ]
    assert hass.data[DATA_UTILITY]["other_energy"][DATA_TARIFF_SENSORS] == [sensors[2]]


@pytest.mark.parametrize(
    ("week_start_day", "offset_days", "expected_cron"),
    [
        (0, 0, "0 0 * * 0"),
        (1, 0, "0 0 * * 1"),
        (1, 6, "0 0 * * 0"),
        (1, 8, "0 0 * * 2"),
    ],
)
def test_weekly_cron_uses_week_start_and_offset(
    week_start_day: int, offset_days: int, expected_cron: str
) -> None:
    """Apply the day offset relative to the selected week start."""
    assert (
        _build_predefined_cron_pattern(
            WEEKLY,
            {"days": offset_days, "hours": 0, "minutes": 0},
            week_start_day,
        )
        == expected_cron
    )
