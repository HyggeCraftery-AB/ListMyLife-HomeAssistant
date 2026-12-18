"""ListMyLife: shopping lists and to-dos in Home Assistant."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import ListMyLifeClient
from .const import CONF_TOKEN
from .coordinator import ListMyLifeConfigEntry, ListMyLifeCoordinator

PLATFORMS: list[Platform] = [Platform.TODO]


async def async_setup_entry(hass: HomeAssistant, entry: ListMyLifeConfigEntry) -> bool:
    """Set up ListMyLife from a config entry."""
    client = ListMyLifeClient(async_get_clientsession(hass), entry.data[CONF_TOKEN])
    coordinator = ListMyLifeCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ListMyLifeConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
