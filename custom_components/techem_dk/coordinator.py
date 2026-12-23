"""Coordinator and normalized Techem consumption data."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import hashlib
import logging
import math
import re
import unicodedata
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import TechemAuthError, TechemClient, TechemConnectionError
from .const import (
    CONF_STATISTICS_START,
    CONF_TENANCY_ID,
    DOMAIN,
    STATISTIC_PREFIX,
)

_LOGGER = logging.getLogger(__name__)


def _room_slug(name: str) -> str:
    """Create a stable ASCII slug from a Danish room name."""
    translated = name.translate(
        str.maketrans(
            {"æ": "ae", "Æ": "Ae", "ø": "oe", "Ø": "Oe", "å": "aa", "Å": "Aa"}
        )
    )
    normalized = unicodedata.normalize("NFKD", translated).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", normalized.lower()).strip("_") or "room"


def _number(value: Any) -> float | None:
    """Return a finite numeric value, rounded to hundredths."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric = float(value)
    if not math.isfinite(numeric):
        return None
    result = round(numeric, 2)
    return result if result >= 0 else None


def _daily_values(row: dict[str, Any], count: int) -> list[float | None]:
    """Normalize API rows regardless of whether values are date- or series-oriented."""
    summary = row.get("summary")
    if isinstance(summary, list) and len(summary) == count:
        return [_number(value) for value in summary]

    values = row.get("values")
    if not isinstance(values, list):
        return [None] * count
    if len(values) == count:
        normalized: list[float | None] = []
        for value in values:
            if isinstance(value, list):
                parts = [_number(item) for item in value]
                normalized.append(
                    round(sum(part for part in parts if part is not None), 2)
                    if any(part is not None for part in parts)
                    else None
                )
            else:
                normalized.append(_number(value))
        return normalized
    matching_series = [
        series for series in values if isinstance(series, list) and len(series) == count
    ]
    if matching_series:
        result: list[float | None] = []
        for index in range(count):
            parts = [_number(series[index]) for series in matching_series]
            result.append(
                round(sum(part for part in parts if part is not None), 2)
                if any(part is not None for part in parts)
                else None
            )
        return result
    return [None] * count


class TechemCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch consumption and publish deterministic external statistics."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: TechemClient,
    ) -> None:
        """Initialize coordinator."""
        self.entry = entry
        self.client = client
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(hours=6),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch, normalize, and publish one consistent snapshot."""
        try:
            tenancy_id = str(self.entry.data[CONF_TENANCY_ID])
            today = dt_util.now().date()
            default_stats_start = date(today.year, 4, 1)
            if default_stats_start > today:
                default_stats_start = date(today.year - 1, 4, 1)
            stats_start = date.fromisoformat(
                self.entry.options.get(
                    CONF_STATISTICS_START, default_stats_start.isoformat()
                )
            )
            meters = await self.client.async_get_meters(tenancy_id)
            consumption = await self.client.async_get_consumption(
                tenancy_id, stats_start.isoformat(), today.isoformat()
            )
        except TechemAuthError as err:
            raise ConfigEntryAuthFailed from err
        except TechemConnectionError as err:
            raise UpdateFailed(str(err)) from err

        timestamps = consumption.get("timestamps", [])
        if not isinstance(timestamps, list):
            raise UpdateFailed("Techem returned invalid daily timestamps")
        days: list[date] = []
        for stamp in timestamps:
            try:
                days.append(datetime.fromisoformat(str(stamp)).date())
            except ValueError as err:
                raise UpdateFailed("Techem returned an invalid timestamp") from err

        room_names: set[str] = set()
        for meter in meters:
            if meter.get("meter_type") not in (None, "hca"):
                continue
            name = meter.get("room_name")
            if isinstance(name, str) and name.strip():
                room_names.add(name.strip())

        rows = consumption.get("rows", [])
        if not isinstance(rows, list):
            raise UpdateFailed("Techem returned invalid room rows")
        for row in rows:
            if isinstance(row, dict):
                name = row.get("room_name")
                if isinstance(name, str) and name.strip():
                    room_names.add(name.strip())
        sorted_names = sorted(room_names, key=str.casefold)
        slug_by_name: dict[str, str] = {}
        used_slugs: set[str] = set()
        for name in sorted_names:
            slug = _room_slug(name)
            if slug in used_slugs:
                slug = f"{slug}_{hashlib.sha1(name.encode()).hexdigest()[:6]}"
            slug_by_name[name] = slug
            used_slugs.add(slug)

        room_values: dict[str, dict[date, float]] = {
            slug_by_name[name]: {} for name in sorted_names
        }
        partial = consumption.get("partial", [])
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = row.get("room_name")
            if not isinstance(name, str) or name.strip() not in slug_by_name:
                continue
            slug = slug_by_name[name.strip()]
            values = _daily_values(row, len(days))
            for index, units in enumerate(values):
                if (
                    units is None
                    or (isinstance(partial, list) and index < len(partial) and partial[index] is True)
                ):
                    continue
                room_values[slug][days[index]] = round(
                    room_values[slug].get(days[index], 0.0) + units, 2
                )

        totals: dict[date, float] = {}
        for day in days:
            if room_values and all(day in values for values in room_values.values()):
                totals[day] = round(
                    sum(values[day] for values in room_values.values()), 2
                )
        result: dict[str, Any] = {
            "rooms": {
                slug_by_name[name]: {
                    "name": name,
                    "daily": room_values[slug_by_name[name]],
                }
                for name in sorted_names
            },
            "daily_total": totals,
            "days": days,
        }
        await self._async_add_statistics(result, stats_start)
        return result

    async def _async_add_statistics(
        self, data: dict[str, Any], statistics_start: date
    ) -> None:
        """Write cumulative daily statistics using the actual measurement dates."""
        try:
            from homeassistant.components.recorder.models import StatisticMeanType
        except ImportError:
            StatisticMeanType = None
        from homeassistant.components.recorder.statistics import (
            async_add_external_statistics,
        )

        series: dict[str, dict[date, float]] = {
            f"{STATISTIC_PREFIX}:{slug}": room["daily"]
            for slug, room in data["rooms"].items()
        }
        series[f"{STATISTIC_PREFIX}:total"] = data["daily_total"]
        for statistic_id, daily in series.items():
            cumulative = 0.0
            rows: list[dict[str, float | datetime]] = []
            for day in sorted(daily):
                if day < statistics_start:
                    continue
                cumulative = round(cumulative + daily[day], 2)
                start = datetime.combine(
                    day,
                    time.min,
                    tzinfo=dt_util.get_time_zone(self.hass.config.time_zone)
                    or dt_util.UTC,
                )
                rows.append(
                    {"start": start, "state": daily[day], "sum": cumulative}
                )
            if not rows:
                continue
            metadata: dict[str, Any] = {
                "statistic_id": statistic_id,
                "source": "techem_dk",
                "name": f"Techem {statistic_id.rsplit(':', 1)[-1]}",
                "unit_of_measurement": "units",
                "has_sum": True,
            }
            if StatisticMeanType is None:
                metadata["has_mean"] = False
            else:
                metadata["unit_class"] = None
                metadata["mean_type"] = StatisticMeanType.NONE
            try:
                async_add_external_statistics(self.hass, metadata, rows)
            except TypeError:
                legacy_metadata = {
                    key: value
                    for key, value in metadata.items()
                    if key not in {"mean_type", "unit_class"}
                }
                legacy_metadata["has_mean"] = False
                try:
                    async_add_external_statistics(self.hass, legacy_metadata, rows)
                except TypeError:
                    _LOGGER.exception(
                        "Could not write Techem long-term statistics for %s",
                        statistic_id,
                    )
