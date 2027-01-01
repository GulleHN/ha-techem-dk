"""Tests for Techem price sensors."""

from datetime import date
from types import SimpleNamespace

from custom_components.techem_dk import sensor
from custom_components.techem_dk.const import (
    CONF_FIXED_DAILY_COST,
    CONF_PRICE_PER_UNIT,
)


def _monthly_price_sensor(options: dict[str, float]) -> sensor.TechemMonthlyPriceSensor:
    coordinator = SimpleNamespace(
        data={"daily_total": {}},
        entry=SimpleNamespace(options=options),
    )
    entity = object.__new__(sensor.TechemMonthlyPriceSensor)
    entity.coordinator = coordinator
    return entity


def test_monthly_price_sensor_exposes_configured_tariffs_without_readings(
    monkeypatch,
) -> None:
    """Tariffs remain available while this month's forecast is unknown."""
    monkeypatch.setattr(sensor, "_today", lambda: date(2027, 1, 1))
    entity = _monthly_price_sensor(
        {
            CONF_PRICE_PER_UNIT: 1.23,
            CONF_FIXED_DAILY_COST: 4.56,
        }
    )

    assert entity.native_value is None
    assert entity.extra_state_attributes == {
        CONF_PRICE_PER_UNIT: 1.23,
        CONF_FIXED_DAILY_COST: 4.56,
    }


def test_monthly_price_sensor_uses_existing_defaults_for_missing_tariffs() -> None:
    """Unset tariff options retain the price sensors' zero defaults."""
    entity = _monthly_price_sensor({})

    assert entity.extra_state_attributes == {
        CONF_PRICE_PER_UNIT: 0.0,
        CONF_FIXED_DAILY_COST: 0.0,
    }
