"""Actions: enter running costs, for example from an automation."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .const import DOMAIN
from .coordinator import ListMyLifeConfigEntry

SERVICE_SET_COST = "set_cost"
ATTR_ENTRY = "config_entry_id"

AMOUNT = vol.All(vol.Coerce(float), vol.Range(min=0))
EVERY = vol.In(["month", "quarter", "half_year", "year"])
PART = vol.Schema(
    {
        vol.Required("name"): cv.string,
        # Without an amount: removes the part.
        vol.Required("amount"): vol.Any(None, AMOUNT),
        vol.Optional("every"): EVERY,
    }
)
SET_COST = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY): cv.string,
        vol.Required("name"): cv.string,
        vol.Optional("kind"): vol.In(
            ["subscription", "car", "fixed", "flat_rate", "once", "income"]
        ),
        vol.Optional("amount"): AMOUNT,
        vol.Optional("every"): EVERY,
        vol.Optional("deal"): vol.In(["lease", "loan", "subscription", "own"]),
        vol.Optional("parts"): vol.All(cv.ensure_list, [PART]),
        vol.Optional("due_month"): cv.matches_regex(r"^\d{4}-(0[1-9]|1[0-2])$"),
    }
)


def _account(hass: HomeAssistant, entry_id: str | None) -> ListMyLifeConfigEntry:
    """The account an action is for; needs to be named only if there are several."""
    loaded = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED and entry_id in (None, entry.entry_id)
    ]
    if len(loaded) == 1:
        return loaded[0]
    raise ServiceValidationError(
        translation_domain=DOMAIN, translation_key="which_account" if loaded else "no_account"
    )


async def _set_cost(call: ServiceCall) -> ServiceResponse:
    """Add a cost, or change the one with this name. One call to ListMyLife."""
    data = dict(call.data)
    coordinator = _account(call.hass, data.pop(ATTR_ENTRY, None)).runtime_data
    answer = await coordinator.async_change(coordinator.client.set_cost(data))
    await coordinator.async_apply_cost(answer)
    if not call.return_response:
        return None
    return {
        "name": answer["name"],
        "per_month": answer["per_month"],
        "already_exists": answer["already_exists"],
        "currency": answer["currency"],
        "month": answer["month"],
    }


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_COST,
        _set_cost,
        schema=SET_COST,
        supports_response=SupportsResponse.OPTIONAL,
    )
