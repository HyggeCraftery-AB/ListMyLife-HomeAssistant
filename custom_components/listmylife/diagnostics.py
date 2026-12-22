"""Diagnostics: counts and plan only, never names, items or the key."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import ListMyLifeConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ListMyLifeConfigEntry
) -> dict[str, Any]:
    """Return what helps to find a problem without personal data."""
    coordinator = entry.runtime_data
    data = coordinator.data
    account = data.account
    return {
        "status": account.get("status"),
        "api_free_until": account.get("api_free_until"),
        "update_interval_seconds": coordinator.update_interval.total_seconds()
        if coordinator.update_interval
        else None,
        "paused_until": coordinator.paused_until.isoformat() if coordinator.paused_until else None,
        "last_update_success": coordinator.last_update_success,
        "lists": [
            {
                "kind": lst.get("kind"),
                "role": lst.get("role"),
                "items": len(data.items_of(list_id)),
            }
            for list_id, lst in data.lists.items()
        ],
        "costs": {
            "allowed": data.cost_summary is not None,
            "entries": len(data.costs),
            "cars": len(data.costs_of("car")),
        },
    }
