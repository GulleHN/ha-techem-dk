"""Sensors for Techem Denmark."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping
from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import TechemConfigEntry
from .const import (
    CONF_ACONTO_MONTHLY,
    CONF_BILLING_START,
    CONF_FIXED_DAILY_COST,
    CONF_PRICE_PER_UNIT,
    CONF_PRICING_ENABLED,
    CONF_TENANCY_ID,
    DOMAIN,
    UNIT_HCA,
)
from .coordinator import TechemCoordinator


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: TechemConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Techem sensors."""
    coordinator = entry.runtime_data
    pricing_enabled = bool(entry.options.get(CONF_PRICING_ENABLED, False))
    entities: list[SensorEntity] = [
        TechemTotalMonthSensor(coordinator, entry),
        TechemForecastSensor(coordinator, entry),
        TechemBillingYearSensor(coordinator, entry),
    ]
    if pricing_enabled:
        entities.append(TechemMonthlyPriceSensor(coordinator, entry))
        entities.append(TechemVariablePriceSensor(coordinator, entry))
        entities.append(TechemAcontoBalanceSensor(coordinator, entry))
    entities.extend(
        TechemRoomSensor(coordinator, entry, slug, room["name"])
        for slug, room in coordinator.data["rooms"].items()
    )
    if pricing_enabled:
        entities.extend(
            TechemRoomPriceSensor(coordinator, entry, slug, room["name"])
            for slug, room in coordinator.data["rooms"].items()
        )
    async_add_entities(entities)
    known_rooms = set(coordinator.data["rooms"])

    @callback
    def add_new_rooms() -> None:
        """Create room entities discovered after the initial setup."""
        new_rooms = set(coordinator.data["rooms"]) - known_rooms
        if not new_rooms:
            return
        known_rooms.update(new_rooms)
        additional: list[SensorEntity] = []
        for slug in sorted(new_rooms):
            room = coordinator.data["rooms"][slug]
            additional.append(TechemRoomSensor(coordinator, entry, slug, room["name"]))
            if pricing_enabled:
                additional.append(
                    TechemRoomPriceSensor(coordinator, entry, slug, room["name"])
                )
        async_add_entities(additional)

    entry.async_on_unload(coordinator.async_add_listener(add_new_rooms))


def _billing_year_start(entry: ConfigEntry, today: date) -> date:
    """Return this year's recurring billing-year start, handling leap-day dates."""
    configured = date.fromisoformat(
        entry.options.get(CONF_BILLING_START, date(today.year, 4, 1).isoformat())
    )
    day = min(configured.day, monthrange(today.year, configured.month)[1])
    start = date(today.year, configured.month, day)
    if start > today:
        year = today.year - 1
        start = date(year, configured.month, min(configured.day, monthrange(year, configured.month)[1]))
    return start


def _today() -> date:
    """Return today's date in Home Assistant's configured timezone."""
    return dt_util.now().date()


def _total_month_units(
    coordinator: TechemCoordinator, today: date
) -> float | None:
    """Return complete-room total for the current month."""
    month_data = [
        value
        for day, value in coordinator.data["daily_total"].items()
        if day.month == today.month and day.year == today.year
    ]
    if not month_data:
        return None
    return round(
        sum(month_data), 2
    )


def _forecast_month_units(
    coordinator: TechemCoordinator, today: date
) -> float | None:
    """Project full-month usage from complete reported days."""
    month_data = [
        value
        for day, value in coordinator.data["daily_total"].items()
        if day.month == today.month and day.year == today.year
    ]
    if not month_data:
        return None
    return round(
        sum(month_data) / len(month_data) * monthrange(today.year, today.month)[1], 2
    )


def _money(value: float) -> float:
    """Round currency values to cents."""
    return round(value + 1e-10, 2)


def _configured_tariffs(options: Mapping[str, Any]) -> tuple[float, float]:
    """Return configured variable and fixed daily prices."""
    return (
        float(options.get(CONF_PRICE_PER_UNIT, 0)),
        float(options.get(CONF_FIXED_DAILY_COST, 0)),
    )


class TechemSensor(CoordinatorEntity[TechemCoordinator], SensorEntity):
    """Base class for Techem sensors."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(
        self,
        coordinator: TechemCoordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
        unique_suffix: str,
        unit: str,
    ) -> None:
        """Initialize a sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_translation_key = description.key
        tenancy_id = str(entry.data[CONF_TENANCY_ID])
        self._attr_unique_id = f"{tenancy_id}_{unique_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, tenancy_id)},
            name=f"Techem ({tenancy_id})",
            manufacturer="Techem Danmark",
        )
        self._attr_native_unit_of_measurement = unit


class TechemTotalMonthSensor(TechemSensor):
    """Total consumption for the current month."""

    entity_description = SensorEntityDescription(key="total_month")

    def __init__(self, coordinator: TechemCoordinator, entry: ConfigEntry) -> None:
        super().__init__(
            coordinator, entry, self.entity_description, "total_month", UNIT_HCA
        )

    @property
    def native_value(self) -> float | None:
        return _total_month_units(self.coordinator, _today())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        today = _today()
        month_data = {
            day: value
            for day, value in self.coordinator.data["daily_total"].items()
            if day.month == today.month and day.year == today.year
        }
        last_day = max(month_data, default=None)
        billing_start = _billing_year_start(self.coordinator.entry, today)
        next_start = date(
            billing_start.year + 1,
            billing_start.month,
            min(
                billing_start.day,
                monthrange(billing_start.year + 1, billing_start.month)[1],
            ),
        )
        return {
            "last_date": last_day.isoformat() if last_day else None,
            "last_day_units": month_data.get(last_day) if last_day else None,
            "reported_days_in_month": len(month_data),
            "days_in_month": monthrange(today.year, today.month)[1],
            "days_in_billing_year": (next_start - billing_start).days,
        }


class TechemForecastSensor(TechemSensor):
    """Forecast full-month consumption from reported days."""

    entity_description = SensorEntityDescription(key="forecast_month")

    def __init__(self, coordinator: TechemCoordinator, entry: ConfigEntry) -> None:
        super().__init__(
            coordinator, entry, self.entity_description, "forecast_month", UNIT_HCA
        )

    @property
    def native_value(self) -> float | None:
        return _forecast_month_units(self.coordinator, _today())


class TechemBillingYearSensor(TechemSensor):
    """Total consumption since the current billing-year start."""

    entity_description = SensorEntityDescription(key="billing_year")

    def __init__(self, coordinator: TechemCoordinator, entry: ConfigEntry) -> None:
        super().__init__(
            coordinator, entry, self.entity_description, "billing_year", UNIT_HCA
        )

    @property
    def native_value(self) -> float | None:
        start = _billing_year_start(self.coordinator.entry, _today())
        year_data = [
            value
            for day, value in self.coordinator.data["daily_total"].items()
            if day >= start
        ]
        return round(sum(year_data), 2) if year_data else None


class TechemRoomSensor(TechemSensor):
    """Current-month consumption for one room."""

    entity_description = SensorEntityDescription(key="room_month")

    def __init__(
        self, coordinator: TechemCoordinator, entry: ConfigEntry, slug: str, room: str
    ) -> None:
        super().__init__(
            coordinator, entry, self.entity_description, f"room_{slug}", UNIT_HCA
        )
        self._slug = slug
        self._attr_translation_placeholders = {"room_name": room}

    @property
    def _month_data(self) -> dict[date, float]:
        today = _today()
        return {
            day: value
            for day, value in self.coordinator.data["rooms"][self._slug]["daily"].items()
            if day.month == today.month and day.year == today.year
        }

    @property
    def native_value(self) -> float | None:
        month_data = self._month_data
        return round(sum(month_data.values()), 2) if month_data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        month_data = self._month_data
        last_day = max(month_data, default=None)
        today = _today()
        total_days = {
            day
            for day in self.coordinator.data["daily_total"]
            if day.month == today.month and day.year == today.year
        }
        total = sum(self.coordinator.data["daily_total"][day] for day in total_days)
        room_share_units = sum(
            self.coordinator.data["rooms"][self._slug]["daily"][day]
            for day in total_days
            if day in self.coordinator.data["rooms"][self._slug]["daily"]
        )
        billing_start = _billing_year_start(self.coordinator.entry, today)
        room_year = sum(
            value
            for day, value in self.coordinator.data["rooms"][self._slug]["daily"].items()
            if day >= billing_start
        )
        return {
            "share_pct": round(room_share_units / total * 100, 1) if total else 0.0,
            "last_date": last_day.isoformat() if last_day else None,
            "last_day_units": month_data.get(last_day) if last_day else None,
            "billing_year_units": round(room_year, 2),
            "reported_days_in_month": len(month_data),
        }


class TechemMonthlyPriceSensor(TechemSensor):
    """Forecast variable plus fixed price for the full month."""

    entity_description = SensorEntityDescription(key="monthly_price")

    def __init__(self, coordinator: TechemCoordinator, entry: ConfigEntry) -> None:
        super().__init__(
            coordinator, entry, self.entity_description, "monthly_price", "DKK"
        )

    @property
    def native_value(self) -> float | None:
        forecast = _forecast_month_units(self.coordinator, _today())
        if forecast is None:
            return None
        today = _today()
        days = monthrange(today.year, today.month)[1]
        variable, fixed = _configured_tariffs(self.coordinator.entry.options)
        return _money(forecast * variable + fixed * days)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        variable, fixed = _configured_tariffs(self.coordinator.entry.options)
        return {
            CONF_PRICE_PER_UNIT: variable,
            CONF_FIXED_DAILY_COST: fixed,
        }


class TechemVariablePriceSensor(TechemSensor):
    """Reported variable price for the current month."""

    entity_description = SensorEntityDescription(key="variable_price")

    def __init__(self, coordinator: TechemCoordinator, entry: ConfigEntry) -> None:
        super().__init__(
            coordinator, entry, self.entity_description, "variable_price", "DKK"
        )

    @property
    def native_value(self) -> float | None:
        units = _total_month_units(self.coordinator, _today())
        if units is None:
            return None
        return _money(units * float(self.coordinator.entry.options.get(CONF_PRICE_PER_UNIT, 0)))


class TechemAcontoBalanceSensor(TechemSensor):
    """Aconto payments less reported variable and fixed costs."""

    entity_description = SensorEntityDescription(key="aconto_balance")

    def __init__(self, coordinator: TechemCoordinator, entry: ConfigEntry) -> None:
        super().__init__(
            coordinator, entry, self.entity_description, "aconto_balance", "DKK"
        )

    @property
    def native_value(self) -> float:
        today = _today()
        start = _billing_year_start(self.coordinator.entry, today)
        monthly_payment = float(
            self.coordinator.entry.options.get(CONF_ACONTO_MONTHLY, 0)
        )
        price_per_unit = float(
            self.coordinator.entry.options.get(CONF_PRICE_PER_UNIT, 0)
        )
        fixed_daily = float(
            self.coordinator.entry.options.get(CONF_FIXED_DAILY_COST, 0)
        )
        month_count = (today.year - start.year) * 12 + today.month - start.month + 1
        units = sum(
            value
            for day, value in self.coordinator.data["daily_total"].items()
            if start <= day <= today
        )
        elapsed_days = (today - start).days + 1
        return _money(
            monthly_payment * month_count
            - units * price_per_unit
            - elapsed_days * fixed_daily
        )


class TechemRoomPriceSensor(TechemSensor):
    """Reported variable price for one room in the current month."""

    entity_description = SensorEntityDescription(key="room_variable_price")

    def __init__(
        self, coordinator: TechemCoordinator, entry: ConfigEntry, slug: str, room: str
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            self.entity_description,
            f"room_{slug}_variable_price",
            "DKK",
        )
        self._slug = slug
        self._attr_translation_placeholders = {"room_name": room}

    @property
    def native_value(self) -> float | None:
        today = _today()
        room_data = {
            day: value
            for day, value in self.coordinator.data["rooms"][self._slug]["daily"].items()
            if day.month == today.month and day.year == today.year
        }
        if not room_data:
            return None
        units = sum(
            value
            for value in room_data.values()
        )
        return _money(
            units * float(self.coordinator.entry.options.get(CONF_PRICE_PER_UNIT, 0))
        )
