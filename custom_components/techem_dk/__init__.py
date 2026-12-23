"""The Techem Denmark integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import TechemClient
from .coordinator import TechemCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]

type TechemConfigEntry = ConfigEntry[TechemCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: TechemConfigEntry) -> bool:
    """Set up Techem Denmark from a config entry."""
    client = TechemClient(
        session=async_get_clientsession(hass),
        email=entry.data["email"],
        password=entry.data["password"],
    )
    coordinator = TechemCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TechemConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
