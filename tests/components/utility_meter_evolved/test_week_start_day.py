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
    CONF_TARIFF,
    CONF_TARIFF_ENTITY,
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
@pytest.mark.parametrize("replace_configuration", [False, True])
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
    replace_configuration: bool,
    configured_day: str,
    country: str,
    expected: int,
) -> None:
    """Resolve locale off-loop while preserving the configuration snapshot."""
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
        CONF_TARIFFS: ["peak", "offpeak"] if replace_configuration else [],
        CONF_WEEK_START_DAY: configured_day,
    }
    entry = MockConfigEntry(domain=DOMAIN, title="Energy meter", options=options)
    entry.add_to_hass(hass)
    hass.data[DATA_UTILITY] = {
        entry.entry_id: {
            **options,
            CONF_TARIFF_ENTITY: None,
            DATA_TARIFF_SENSORS: [],
        }
    }
    discovery_info = {
        tariff: {**options, CONF_METER: entry.entry_id, CONF_TARIFF: tariff}
        for tariff in options[CONF_TARIFFS] or [None]
    }
    add_executor_job = hass.async_add_executor_job

    async def resolve_with_config_update(target, *args):
        """Replace settings while the locale executor job is pending."""
        job = add_executor_job(target, *args)
        if replace_configuration:
            updated_options = {
                **options,
                CONF_SOURCE_SENSOR: "sensor.new_energy",
                CONF_METER_TYPE: "daily",
                CONF_METER_OFFSET: {"days": 1, "hours": 2, "minutes": 3},
                CONF_METER_NET_CONSUMPTION: True,
                CONF_METER_PERIODICALLY_RESETTING: False,
                CONF_SENSOR_ALWAYS_AVAILABLE: True,
                CONF_SOURCE_CALC_MULTIPLIER: 2,
                CONF_TARIFFS: ["new_tariff"],
            }
            hass.config_entries.async_update_entry(entry, options=updated_options)
            hass.data[DATA_UTILITY][entry.entry_id] = {
                **hass.data[DATA_UTILITY][entry.entry_id],
                **updated_options,
            }
            for tariff in discovery_info:
                discovery_info[tariff] = {
                    **updated_options,
                    CONF_METER: entry.entry_id,
                    CONF_TARIFF: "new_tariff",
                }
        return await job

    resolver = MagicMock(wraps=_resolve_week_start_day)

    def resolve(configured_day, language, country):
        """Verify the full resolver runs in a worker thread."""
        assert get_ident() != event_loop_thread
        return resolver(configured_day, language, country)

    platform = MagicMock()
    platform.async_add_entities = AsyncMock()
    with (
        patch.object(
            hass, "async_add_executor_job", side_effect=resolve_with_config_update
        ),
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
                discovery_info,
            )
            configured_day = "default"
            expected = 0 if country == "US" else 1

    expected_tariffs = options[CONF_TARIFFS] or [None]
    resolver.assert_called_once_with(configured_day, "en", country)
    assert meter_sensor.call_count == len(expected_tariffs)
    for call, tariff in zip(meter_sensor.call_args_list, expected_tariffs, strict=True):
        assert call.kwargs["week_start_day"] == expected
        assert call.kwargs["source_entity"] == options[CONF_SOURCE_SENSOR]
        assert call.kwargs["meter_type"] == options[CONF_METER_TYPE]
        assert call.kwargs["meter_offset"] == options[CONF_METER_OFFSET]
        assert call.kwargs["net_consumption"] is False
        assert call.kwargs["periodically_resetting"] is True
        assert call.kwargs["sensor_always_available"] is False
        assert call.kwargs["source_calc_multiplier"] == 1
        assert call.kwargs["tariff"] == tariff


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
        resolve.side_effect = error_type()
        with pytest.raises(error_type):
            await async_setup_platform(hass, {}, add_entities, discovery_info)

        meter_sensor.assert_not_called()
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


async def test_platform_tariffs_share_locale_snapshot(hass: HomeAssistant) -> None:
    """All tariffs use the initial locale even if it changes during setup."""
    hass.config.language = "en"
    hass.config.country = "US"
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
    hass.data[DATA_UTILITY] = {"energy": {**options, DATA_TARIFF_SENSORS: []}}
    added_entities = MagicMock()

    def create_sensor(**kwargs):
        hass.config.language = "de"
        hass.config.country = "DE"
        return MagicMock()

    with (
        patch(
            "custom_components.utility_meter_next_gen.sensor._resolve_week_start_day",
            wraps=_resolve_week_start_day,
        ) as resolver,
        patch(
            "custom_components.utility_meter_next_gen.sensor.UtilityMeterSensor",
            side_effect=create_sensor,
        ) as meter_sensor,
        patch(
            "custom_components.utility_meter_next_gen.sensor.entity_platform.async_get_current_platform",
        ),
    ):
        await async_setup_platform(
            hass,
            {},
            added_entities,
            {
                tariff: {**options, CONF_METER: "energy", CONF_TARIFF: tariff}
                for tariff in ("peak", "offpeak")
            },
        )

    resolver.assert_called_once_with("default", "en", "US")
    assert meter_sensor.call_count == 2
    assert [call.kwargs["week_start_day"] for call in meter_sensor.call_args_list] == [
        0,
        0,
    ]
    added_entities.assert_called_once_with(
        hass.data[DATA_UTILITY]["energy"][DATA_TARIFF_SENSORS]
    )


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
