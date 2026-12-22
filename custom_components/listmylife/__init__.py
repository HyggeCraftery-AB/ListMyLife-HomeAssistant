"""ListMyLife: shopping lists, to-dos and running costs in Home Assistant."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import ListMyLifeClient
from .const import CONF_TOKEN, DOMAIN
from .coordinator import ListMyLifeConfigEntry, ListMyLifeCoordinator, find_device
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.TODO]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ListMyLifeConfigEntry) -> bool:
    """Set up ListMyLife from a config entry."""
    client = ListMyLifeClient(async_get_clientsession(hass), entry.data[CONF_TOKEN])
    coordinator = ListMyLifeCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Up to 1.0.2 all lists hung on one account device. Each list is its own device now; the
    # entities moved over while they were added, so the empty old device can go.
    if old := find_device(hass, entry, str(entry.unique_id)):
        dr.async_get(hass).async_remove_device(old.id)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ListMyLifeConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
