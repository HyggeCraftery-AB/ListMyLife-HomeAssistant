"""ListMyLife lists as to-do lists in Home Assistant."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import ListMyLifeError, ListMyLifeLimitError, ListMyLifeNotFoundError
from .const import DOMAIN
from .coordinator import ListMyLifeConfigEntry, ListMyLifeCoordinator, sort_key
from .recurrence import next_due

PARALLEL_UPDATES = 0

BASE_FEATURES = (
    TodoListEntityFeature.CREATE_TODO_ITEM
    | TodoListEntityFeature.UPDATE_TODO_ITEM
    | TodoListEntityFeature.DELETE_TODO_ITEM
    | TodoListEntityFeature.MOVE_TODO_ITEM
    | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
)
TODO_FEATURES = (
    BASE_FEATURES
    | TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
    | TodoListEntityFeature.SET_DUE_DATETIME_ON_ITEM
)
SORT_GAP = 1000.0
# Unique ids of lists that already got their name as alias (in the config entry data).
ALIASED = "aliased"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ListMyLifeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one to-do entity per list, and new lists when they appear."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new_lists() -> None:
        new = [lid for lid in coordinator.data.lists if lid not in known]
        known.update(new)
        if new:
            async_add_entities(ListMyLifeTodoList(coordinator, lid) for lid in new)

    add_new_lists()
    entry.async_on_unload(coordinator.async_add_listener(add_new_lists))


def _due(item: dict[str, Any]) -> date | datetime | None:
    if not item.get("due_date"):
        return None
    day = date.fromisoformat(item["due_date"])
    if not item.get("due_time"):
        return day
    hour, minute = (int(x) for x in item["due_time"].split(":")[:2])
    return datetime(
        day.year, day.month, day.day, hour, minute, tzinfo=dt_util.get_default_time_zone()
    )


def _schedule(item: dict[str, Any], due: date | datetime | None) -> dict[str, Any]:
    """Every schedule field: the API replaces the whole schedule when one is sent."""
    if due is None:
        return {
            "due_date": None,
            "due_time": None,
            "remind_offset_min": None,
            "remind_for": None,
            "repeat": None,
            "repeat_days": None,
        }
    if isinstance(due, datetime):
        local = dt_util.as_local(due)
        due_date, due_time = local.date().isoformat(), local.strftime("%H:%M")
    else:
        due_date, due_time = due.isoformat(), None
    return {
        "due_date": due_date,
        "due_time": due_time,
        "remind_offset_min": item.get("remind_offset_min"),
        "remind_for": item.get("remind_for"),
        "repeat": item.get("repeat"),
        "repeat_days": item.get("repeat_days"),
    }


def to_todo_item(item: dict[str, Any]) -> TodoItem:
    """Map an item of the API to Home Assistant."""
    done_at = item.get("done_at")
    return TodoItem(
        uid=item["id"],
        summary=item["name"],
        status=TodoItemStatus.COMPLETED if item.get("done") else TodoItemStatus.NEEDS_ACTION,
        description=item.get("note") or None,
        due=_due(item),
        completed=dt_util.parse_datetime(done_at) if done_at else None,
    )


class ListMyLifeTodoList(CoordinatorEntity[ListMyLifeCoordinator], TodoListEntity):
    """One ListMyLife list (shopping, shops or to-dos)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ListMyLifeCoordinator, list_id: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        self._list_id = list_id
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.unique_id}_{list_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(entry.unique_id))},
            name="ListMyLife",
            manufacturer="HyggeCraftery AB",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://listmylife.cloud.hyggecraftery.com",
        )
        kind = self._list.get("kind")
        self._attr_supported_features = TODO_FEATURES if kind == "todo" else BASE_FEATURES
        self._attr_icon = (
            "mdi:checkbox-marked-circle-outline" if kind == "todo" else "mdi:cart-outline"
        )

    async def async_added_to_hass(self) -> None:
        """Give a new list its plain name as alias once, so Assist knows "Lebensmittel"."""
        await super().async_added_to_hass()
        self._alias_once()

    @callback
    def _alias_once(self) -> None:
        entry = self.coordinator.config_entry
        done = list(entry.data.get(ALIASED, []))
        name = self._list.get("name")
        if not name or self._attr_unique_id in done:
            return
        registry = er.async_get(self.hass)
        reg_entry = registry.async_get(self.entity_id)
        if reg_entry is None:
            return
        current = reg_entry.aliases
        # Leave aliases the owner set alone. Since 2026 the list also holds a marker for the
        # full name (not a string); before that it was a set of strings.
        if not any(isinstance(a, str) for a in current):
            aliases: Any = {*current, name} if isinstance(current, set) else [*current, name]
            registry.async_update_entity(self.entity_id, aliases=aliases)
        # Only once: an alias the owner removes or changes stays as they left it.
        done.append(self._attr_unique_id)
        self.hass.config_entries.async_update_entry(entry, data={**entry.data, ALIASED: done})

    @property
    def _list(self) -> dict[str, Any]:
        return self.coordinator.data.lists.get(self._list_id, {})

    @property
    def name(self) -> str | None:
        """The name the list has in the app."""
        return self._list.get("name") or "ListMyLife"

    @property
    def available(self) -> bool:
        """Gone when the list was deleted or no longer shared."""
        return super().available and self._list_id in self.coordinator.data.lists

    @property
    def todo_items(self) -> list[TodoItem] | None:
        """Items in the order of the app."""
        return [to_todo_item(i) for i in self.coordinator.data.items_of(self._list_id)]

    def _item(self, uid: str) -> dict[str, Any]:
        item = self.coordinator.data.items.get(uid)
        if item is None or item["list_id"] != self._list_id:
            raise HomeAssistantError(f"Item {uid} is not on this list")
        return item

    async def _call(self, coro: Any) -> Any:
        try:
            return await coro
        except ListMyLifeLimitError as err:
            self.coordinator.handle_limit(err)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="limit_reached",
                translation_placeholders={"message": str(err)},
            ) from err
        except ListMyLifeError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="api_error",
                translation_placeholders={"message": str(err)},
            ) from err

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add an item; the server picks the department."""
        data: dict[str, Any] = {"name": item.summary or ""}
        if item.description:
            data["note"] = item.description
        if item.due is not None:
            data.update(_schedule({}, item.due))
        created = await self._call(self.coordinator.client.create_item(self._list_id, data))
        self.coordinator.apply_item(created)

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Send only what changed."""
        current = self._item(str(item.uid))
        patch: dict[str, Any] = {}
        if item.summary is not None and item.summary != current["name"]:
            patch["name"] = item.summary
        if (item.description or None) != (current.get("note") or None):
            patch["note"] = item.description or None
        has_due = bool(self._attr_supported_features & TodoListEntityFeature.SET_DUE_DATE_ON_ITEM)
        if has_due and item.due != _due(current):
            patch.update(_schedule(current, item.due))
        done = item.status == TodoItemStatus.COMPLETED
        if done != bool(current.get("done")):
            due = patch.get("due_date", current.get("due_date"))
            repeat = current.get("repeat") if "repeat" not in patch else patch["repeat"]
            nxt = (
                next_due(
                    date.fromisoformat(due),
                    repeat,
                    current.get("repeat_days"),
                    dt_util.now().date(),
                )
                if done and due and repeat
                else None
            )
            if nxt is not None:
                # Repeating to-do: like the app, move it to the next date and keep it open.
                patch.update(_schedule({**current, **patch}, _due({**current, **patch})))
                patch["due_date"] = nxt.isoformat()
            else:
                patch["done"] = done
        if not patch:
            return
        updated = await self._call(self.coordinator.client.update_item(current["id"], patch))
        self.coordinator.apply_item(updated)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete every item given (one call each)."""
        done: list[str] = []
        try:
            for uid in uids:
                self._item(uid)
                try:
                    await self._call(self.coordinator.client.delete_item(uid))
                except HomeAssistantError as err:
                    if not isinstance(err.__cause__, ListMyLifeNotFoundError):
                        raise
                done.append(uid)
        finally:
            self.coordinator.remove_items(done)

    async def async_move_todo_item(self, uid: str, previous_uid: str | None = None) -> None:
        """Place the item after `previous_uid` (top if None), like dragging in the app."""
        moving = self._item(uid)
        others = [i for i in self.coordinator.data.items_of(self._list_id) if i["id"] != uid]
        if previous_uid is None:
            new_sort = (sort_key(others[0]) - SORT_GAP) if others else 0.0
        else:
            index = next((n for n, i in enumerate(others) if i["id"] == previous_uid), None)
            if index is None:
                raise HomeAssistantError(f"Item {previous_uid} is not on this list")
            before = sort_key(others[index])
            if index + 1 < len(others):
                new_sort = (before + sort_key(others[index + 1])) / 2
            else:
                new_sort = before + SORT_GAP
        updated = await self._call(
            self.coordinator.client.update_item(moving["id"], {"sort": new_sort})
        )
        self.coordinator.apply_item(updated)
