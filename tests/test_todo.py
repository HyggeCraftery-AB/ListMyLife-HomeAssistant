"""To-do entities, changes and the Free plan."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.todo import DOMAIN as TODO_DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.listmylife.const import API_BASE, DOMAIN, FAST_INTERVAL, SLOW_INTERVAL
from custom_components.listmylife.coordinator import next_monday_utc, poll_interval

from .conftest import SHOP_LIST, SYNC_URL, TODO_LIST, item, sync_answer

SHOP = "todo.einkauf"
TODO = "todo.to_do"


async def setup(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry, **account) -> None:
    aioclient_mock.post(SYNC_URL, json=sync_answer(**account))
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def get_items(hass: HomeAssistant, entity_id: str) -> list[dict]:
    result = await hass.services.async_call(
        TODO_DOMAIN,
        "get_items",
        {},
        target={"entity_id": entity_id},
        blocking=True,
        return_response=True,
    )
    return result[entity_id]["items"]


async def test_lists_become_entities(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(SHOP).state == "2"
    assert hass.states.get(TODO).state == "1"
    items = await get_items(hass, SHOP)
    # Newest first, like the app.
    assert [i["summary"] for i in items] == ["Brot", "Milch"]
    todo = (await get_items(hass, TODO))[0]
    assert todo["due"].startswith("2026-12-18T19:00:00")
    # The key goes as bearer token, the cursor is empty at first.
    assert aioclient_mock.mock_calls[0][2] == {"changes": [], "features": ["costs"]}
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == "Bearer secret-key"


async def test_add_item_without_extra_sync(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    aioclient_mock.post(
        f"{API_BASE}/v1/lists/{SHOP_LIST}/items",
        json=item("i3", SHOP_LIST, "Eier", added_at="2026-12-18T10:00:00Z"),
        status=201,
    )
    calls = aioclient_mock.call_count
    await hass.services.async_call(
        TODO_DOMAIN, "add_item", {"item": "Eier"}, target={"entity_id": SHOP}, blocking=True
    )
    assert aioclient_mock.call_count == calls + 1
    assert aioclient_mock.mock_calls[-1][2] == {"name": "Eier"}
    assert hass.states.get(SHOP).state == "3"


async def test_tick_off_and_rename(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    aioclient_mock.patch(
        f"{API_BASE}/v1/items/i1", json=item("i1", SHOP_LIST, "Hafermilch", done=True)
    )
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {"item": "Milch", "rename": "Hafermilch", "status": "completed"},
        target={"entity_id": SHOP},
        blocking=True,
    )
    assert aioclient_mock.mock_calls[-1][2] == {"name": "Hafermilch", "done": True}
    assert hass.states.get(SHOP).state == "1"


async def test_repeating_todo_moves_to_next_date(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-18T12:00:00+01:00")
    await setup(hass, aioclient_mock, config_entry)
    aioclient_mock.patch(
        f"{API_BASE}/v1/items/t1",
        json=item(
            "t1", TODO_LIST, "Müll raus", due_date="2026-12-25", due_time="19:00", repeat="weekly"
        ),
    )
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {"item": "t1", "status": "completed"},
        target={"entity_id": TODO},
        blocking=True,
    )
    sent = aioclient_mock.mock_calls[-1][2]
    assert "done" not in sent
    assert sent["due_date"] == "2026-12-25"
    assert sent["due_time"] == "19:00"
    assert sent["repeat"] == "weekly"
    assert hass.states.get(TODO).state == "1"


async def test_due_change_keeps_repeat(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    aioclient_mock.patch(
        f"{API_BASE}/v1/items/t1", json=item("t1", TODO_LIST, "Müll raus", due_date="2026-12-20")
    )
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {"item": "t1", "due_date": "2026-12-20"},
        target={"entity_id": TODO},
        blocking=True,
    )
    sent = aioclient_mock.mock_calls[-1][2]
    assert sent["due_date"] == "2026-12-20"
    assert sent["due_time"] is None
    assert sent["repeat"] == "weekly"


async def test_shopping_list_has_no_due_date(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    with pytest.raises(Exception):  # noqa: B017
        await hass.services.async_call(
            TODO_DOMAIN,
            "add_item",
            {"item": "x", "due_date": "2026-12-20"},
            target={"entity_id": SHOP},
            blocking=True,
        )


async def test_delete_and_move(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    aioclient_mock.delete(f"{API_BASE}/v1/items/i2", status=204)
    await hass.services.async_call(
        TODO_DOMAIN, "remove_item", {"item": ["Brot"]}, target={"entity_id": SHOP}, blocking=True
    )
    assert hass.states.get(SHOP).state == "1"


async def test_move_between_neighbours(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    entity = hass.data["todo"].get_entity(SHOP)
    aioclient_mock.patch(f"{API_BASE}/v1/items/i1", json=item("i1", SHOP_LIST, "Milch", sort=-1e15))
    await entity.async_move_todo_item("i1", None)
    sent = aioclient_mock.mock_calls[-1][2]
    from datetime import UTC, datetime

    brot_key = -datetime(2026, 12, 18, 9, tzinfo=UTC).timestamp() * 1000
    assert sent == {"sort": brot_key - 1000}
    # Between Brot and Milch: the middle of both.
    aioclient_mock.patch(f"{API_BASE}/v1/items/i2", json=item("i2", SHOP_LIST, "Brot"))
    await entity.async_move_todo_item("i2", "i1")
    assert aioclient_mock.mock_calls[-1][2] == {"sort": -1e15 + 1000}


async def test_free_after_30_days_polls_twice_a_day() -> None:
    from homeassistant.util import dt as dt_util

    now = dt_util.parse_datetime("2026-12-18T10:00:00Z")
    assert poll_interval({"status": "pro"}, now) == FAST_INTERVAL
    assert (
        poll_interval({"status": "free", "api_free_until": "2026-12-30T00:00:00Z"}, now)
        == FAST_INTERVAL
    )
    assert (
        poll_interval({"status": "free", "api_free_until": "2026-12-01T00:00:00Z"}, now)
        == SLOW_INTERVAL
    )
    assert next_monday_utc(now).isoformat() == "2026-12-21T00:00:00+00:00"


async def test_calls_used_up_keeps_state_and_raises_issue(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-18T10:00:00+00:00")
    await setup(hass, aioclient_mock, config_entry, api_free_until="2026-12-01T00:00:00Z")
    coordinator = config_entry.runtime_data
    assert coordinator.update_interval == SLOW_INTERVAL
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        SYNC_URL,
        status=402,
        json={"error": "limit_reached", "limit": "api_calls", "message": "used up"},
    )
    freezer.tick(SLOW_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SHOP).state == "2"
    assert ir.async_get(hass).async_get_issue(DOMAIN, "api_calls_used_up")
    # Nothing is asked until Monday.
    calls = aioclient_mock.call_count
    freezer.tick(timedelta(hours=13))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == calls


async def test_expired_key_starts_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    aioclient_mock.post(SYNC_URL, status=401, json={"error": "unauthorized"})
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert flows[0]["context"]["source"] == "reauth"


async def test_list_removed_in_app(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        SYNC_URL,
        json={
            "cursor": "101",
            "account": {"status": "free", "api_free_until": "2099-01-01T00:00:00Z"},
            "lists": [],
            "items": [],
            "list_ids": [TODO_LIST],
        },
    )
    freezer.tick(FAST_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    # The list's device and entity are gone, the other list stays.
    assert hass.states.get(SHOP) is None
    assert er.async_get(hass).async_get(SHOP) is None
    assert hass.states.get(TODO) is not None
    assert aioclient_mock.mock_calls[-1][2]["cursor"] == "100"


async def test_each_list_is_a_device_named_like_the_list(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    assert hass.states.get(SHOP).attributes["friendly_name"] == "Einkauf"
    entity = er.async_get(hass).async_get(SHOP)
    device = dr.async_get(hass).async_get(entity.device_id)
    assert device.name == "Einkauf"
    assert device.model == "Shopping list"


async def test_old_account_device_is_removed_and_entity_kept(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    old = devices.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, str(config_entry.unique_id))},
        name="ListMyLife",
    )
    entities = er.async_get(hass)
    entities.async_get_or_create(
        "todo",
        DOMAIN,
        f"{config_entry.unique_id}_{SHOP_LIST}",
        suggested_object_id="listmylife_einkauf",
        config_entry=config_entry,
        device_id=old.id,
    )
    await setup(hass, aioclient_mock, config_entry)
    assert devices.async_get(old.id) is None
    # Same entity id as before, now on the list's own device.
    moved = entities.async_get("todo.listmylife_einkauf")
    assert moved is not None
    assert devices.async_get(moved.device_id).name == "Einkauf"


async def test_list_renamed_in_app_renames_device(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup(hass, aioclient_mock, config_entry)
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        SYNC_URL,
        json={
            "cursor": "101",
            "account": {"status": "free", "api_free_until": "2099-01-01T00:00:00Z"},
            "lists": [{"id": SHOP_LIST, "kind": "food", "name": "Lebensmittel", "deleted": False}],
            "items": [],
            "list_ids": [SHOP_LIST, TODO_LIST],
        },
    )
    freezer.tick(FAST_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    entity = er.async_get(hass).async_get(SHOP)
    assert dr.async_get(hass).async_get(entity.device_id).name == "Lebensmittel"
