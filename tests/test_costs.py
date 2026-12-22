"""Costs of the planner: sensors, the action and what happens without permission."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.listmylife.const import API_BASE, CONF_TOKEN, DOMAIN, FAST_INTERVAL
from custom_components.listmylife.diagnostics import async_get_config_entry_diagnostics

from .conftest import ACCOUNT_ID, SYNC_URL, sync_answer

LEFT = "sensor.costs_left_over_per_month"
SUBSCRIPTIONS = "sensor.costs_subscriptions"
CAR = "sensor.costs_volvo_v60"
COSTS_URL = f"{API_BASE}/v1/costs"


def cost(cost_id: str, kind: str, name: str, per_month: float, **extra: Any) -> dict[str, Any]:
    """A cost as the API sends it."""
    return {
        "id": cost_id,
        "kind": kind,
        "name": name,
        "amount": per_month,
        "every": "month",
        "deal": None,
        "parts": [],
        "due_month": None,
        "per_month": per_month,
        "added_at": "2026-12-22T05:00:00Z",
        "updated_at": "2026-12-22T05:00:00Z",
        "deleted": False,
        **extra,
    }


VOLVO = cost(
    "c1",
    "car",
    "Volvo V60",
    4395.0,
    amount=3995.0,
    deal="lease",
    parts=[{"name": "Insurance", "amount": 4800.0, "every": "year"}],
)
NETFLIX = cost("c2", "subscription", "Netflix", 149.0)
SALARY = cost("c3", "income", "Salary", 30000.0)


def summary(left: float = 25456.0, **groups: float) -> dict[str, Any]:
    """The sums the API sends with them."""
    return {
        "currency": "SEK",
        "month": {"income": 30000.0, "costs": 30000.0 - left, "left": left},
        "year": {"income": 360000.0, "costs": 0.0, "once": 0.0, "left": 0.0},
        "groups": {"fixed": 0.0, "cars": 4395.0, "subscriptions": 149.0, "flat_rates": 0.0}
        | groups,
    }


def allowed(*costs: dict[str, Any], sums: dict[str, Any] | None = None) -> dict[str, Any]:
    """A sync answer with costs."""
    return {**sync_answer(), "costs": list(costs), "cost_summary": sums or summary()}


async def setup(
    hass: HomeAssistant, mock: AiohttpClientMocker, entry: MockConfigEntry, answer: dict[str, Any]
) -> None:
    """Connect with this first answer."""
    mock.post(SYNC_URL, json=answer)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def next_update(
    hass: HomeAssistant,
    mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    answer: dict[str, Any],
) -> None:
    """Let the next poll bring this answer."""
    mock.clear_requests()
    mock.post(SYNC_URL, json=answer)
    freezer.tick(FAST_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def device_names(hass: HomeAssistant, entry: MockConfigEntry) -> set[str | None]:
    """Names of the devices of this account."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return {device.name for device in devices}


async def set_cost(hass: HomeAssistant, **data: Any) -> Any:
    """Run the action and return its answer."""
    return await hass.services.async_call(
        DOMAIN, "set_cost", data, blocking=True, return_response=True
    )


async def test_nothing_without_permission(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, sync_answer())
    assert hass.states.async_entity_ids("sensor") == []
    assert device_names(hass, config_entry) == {"Einkauf", "To-do"}


async def test_sums_and_cars_are_sensors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, allowed(VOLVO, NETFLIX, SALARY))
    left = hass.states.get(LEFT)
    assert left.state == "25456.0"
    assert left.attributes["unit_of_measurement"] == "SEK"
    assert left.attributes["friendly_name"] == "Costs Left over per month"
    assert hass.states.get(SUBSCRIPTIONS).attributes["entries"] == {"Netflix": 149.0}
    car = hass.states.get(CAR)
    assert car.state == "4395.0"
    assert car.attributes["deal"] == "lease"
    assert car.attributes["entries"] == {"lease": 3995.0, "Insurance": 400.0}
    assert len(hass.states.async_entity_ids("sensor")) == 8
    # Everything came with the one call for the lists.
    assert aioclient_mock.call_count == 1


async def test_two_entries_with_one_name_add_up(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    second = cost("c5", "subscription", "Netflix", 99.0)
    sums = summary(subscriptions=248.0)
    await setup(hass, aioclient_mock, config_entry, allowed(NETFLIX, second, sums=sums))
    subscriptions = hass.states.get(SUBSCRIPTIONS)
    assert subscriptions.state == "248.0"
    assert subscriptions.attributes["entries"] == {"Netflix": 248.0}


async def test_currency_of_home_assistant_until_the_app_has_one(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    hass.config.currency = "EUR"
    sums = {**summary(), "currency": None}
    await setup(hass, aioclient_mock, config_entry, allowed(NETFLIX, sums=sums))
    assert hass.states.get(LEFT).attributes["unit_of_measurement"] == "EUR"


async def test_removed_car_and_switched_off(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup(hass, aioclient_mock, config_entry, allowed(VOLVO, NETFLIX, SALARY))
    gone = allowed({**VOLVO, "deleted": True}, sums=summary(29851.0, cars=0.0))
    await next_update(hass, aioclient_mock, freezer, gone)
    assert hass.states.get(CAR) is None
    assert er.async_get(hass).async_get(CAR) is None
    assert hass.states.get(LEFT).state == "29851.0"

    # Switched off in the app: the device goes with everything on it, the lists stay.
    await next_update(hass, aioclient_mock, freezer, sync_answer())
    assert hass.states.async_entity_ids("sensor") == []
    assert device_names(hass, config_entry) == {"Einkauf", "To-do"}

    # Switched on again: all of it comes back.
    await next_update(hass, aioclient_mock, freezer, allowed(VOLVO, NETFLIX, SALARY))
    assert hass.states.get(CAR).state == "4395.0"


async def test_restart_with_used_up_calls_keeps_the_sensors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, allowed(VOLVO, NETFLIX, SALARY))
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        SYNC_URL,
        status=402,
        json={"error": "limit_reached", "limit": "api_calls", "message": "used up"},
    )
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(CAR) is not None
    assert er.async_get(hass).async_get(LEFT) is not None


async def test_set_cost_shows_at_once(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, allowed(VOLVO, NETFLIX, SALARY))
    answer = {
        **cost("c4", "subscription", "Spotify", 129.0),
        "already_exists": False,
        "currency": "SEK",
        "month": {"income": 30000.0, "costs": 4673.0, "left": 25327.0},
    }
    aioclient_mock.post(COSTS_URL, json=answer, status=201)
    result = await set_cost(hass, name="Spotify", kind="subscription", amount="129")
    await hass.async_block_till_done()
    assert aioclient_mock.mock_calls[-1][2] == {
        "name": "Spotify",
        "kind": "subscription",
        "amount": 129.0,
        "on_existing": "update",
    }
    assert result["month"]["left"] == 25327.0
    assert result["already_exists"] is False
    assert hass.states.get(LEFT).state == "25327.0"
    subscriptions = hass.states.get(SUBSCRIPTIONS)
    assert subscriptions.state == "278.0"
    assert subscriptions.attributes["entries"] == {"Netflix": 149.0, "Spotify": 129.0}
    # A group without entries reads the same as after an update, not "0".
    assert hass.states.get("sensor.costs_budgets").state == "0.0"
    # One call for the first update, one for the change.
    assert aioclient_mock.call_count == 2


async def test_set_cost_is_not_undone_by_a_running_update(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    before = allowed(VOLVO, NETFLIX, SALARY)
    await setup(hass, aioclient_mock, config_entry, before)
    started, answered = asyncio.Event(), asyncio.Event()

    async def slow_answer(method: str, url: str, data: Any) -> AiohttpClientMockResponse:
        started.set()
        await answered.wait()
        return AiohttpClientMockResponse(method, url, json=before)

    aioclient_mock.clear_requests()
    aioclient_mock.post(SYNC_URL, side_effect=slow_answer)
    month = {"income": 30000.0, "costs": 4564.0, "left": 25436.0}
    changed = {**NETFLIX, "amount": 169.0, "per_month": 169.0}
    aioclient_mock.post(
        COSTS_URL, json={**changed, "already_exists": True, "currency": "SEK", "month": month}
    )
    update = hass.async_create_task(config_entry.runtime_data.async_refresh())
    await started.wait()
    change = hass.async_create_task(set_cost(hass, name="Netflix", amount=169))
    for _ in range(10):
        await asyncio.sleep(0)
    answered.set()
    await asyncio.gather(update, change)
    assert hass.states.get(LEFT).state == "25436.0"
    assert hass.states.get(SUBSCRIPTIONS).state == "169.0"


async def test_set_cost_right_after_allowing_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, sync_answer())
    aioclient_mock.clear_requests()
    aioclient_mock.post(SYNC_URL, json=allowed(VOLVO, NETFLIX, SALARY))
    month = {"income": 30000.0, "costs": 4544.0, "left": 25456.0}
    aioclient_mock.post(
        COSTS_URL, json={**NETFLIX, "already_exists": True, "currency": "SEK", "month": month}
    )
    await set_cost(hass, name="netflix", amount=149)
    await hass.async_block_till_done()
    # Home Assistant knew no costs yet, so it fetches all of them.
    assert hass.states.get(CAR).state == "4395.0"


async def test_set_cost_without_permission_says_where_to_allow_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, sync_answer())
    aioclient_mock.post(COSTS_URL, status=403, json={"error": "costs_off", "message": "off"})
    with pytest.raises(HomeAssistantError) as err:
        await set_cost(hass, name="Netflix", kind="subscription", amount=149)
    assert err.value.translation_key == "costs_off"


async def test_set_cost_needs_one_account(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, allowed(NETFLIX))
    other = MockConfigEntry(
        domain=DOMAIN, unique_id=f"{ACCOUNT_ID}-2", title="Other", data={CONF_TOKEN: "k"}
    )
    other.add_to_hass(hass)
    await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await set_cost(hass, name="Netflix", amount=99)
    assert err.value.translation_key == "which_account"
    for entry in (config_entry, other):
        await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await set_cost(hass, name="Netflix", amount=99)
    assert err.value.translation_key == "no_account"


async def test_diagnostics_hold_counts_only(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await setup(hass, aioclient_mock, config_entry, allowed(VOLVO, NETFLIX, SALARY))
    found = await async_get_config_entry_diagnostics(hass, config_entry)
    assert found["costs"] == {"allowed": True, "entries": 3, "cars": 1}
    assert "Netflix" not in str(found)
