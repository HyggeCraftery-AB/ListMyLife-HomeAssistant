"""Keeps the lists and items of one ListMyLife account up to date."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    ListMyLifeAuthError,
    ListMyLifeClient,
    ListMyLifeCostsOffError,
    ListMyLifeError,
    ListMyLifeLimitError,
)
from .const import DOMAIN, FAST_INTERVAL, ISSUE_CALLS_USED_UP, SLOW_INTERVAL

_LOGGER = logging.getLogger(__name__)

type ListMyLifeConfigEntry = ConfigEntry[ListMyLifeCoordinator]

# Group of running costs in `cost_summary` -> kind of its entries.
COST_GROUPS = {
    "fixed": "fixed",
    "cars": "car",
    "subscriptions": "subscription",
    "flat_rates": "flat_rate",
}


@dataclass
class ListMyLifeData:
    """Everything the entities show."""

    account: dict[str, Any] = field(default_factory=dict)
    lists: dict[str, dict[str, Any]] = field(default_factory=dict)
    items: dict[str, dict[str, Any]] = field(default_factory=dict)
    costs: dict[str, dict[str, Any]] = field(default_factory=dict)
    # What the costs add up to (currency, month, groups). None: this connection may not see them,
    # which is the default until the user allows it in the app.
    cost_summary: dict[str, Any] | None = None

    def costs_of(self, kind: str) -> list[dict[str, Any]]:
        """All costs of a kind, the most expensive first."""
        return sorted(
            (c for c in self.costs.values() if c["kind"] == kind),
            key=lambda c: (-c["per_month"], c["name"]),
        )

    def items_of(self, list_id: str) -> list[dict[str, Any]]:
        """Open and done items of a list, in the order of the app."""
        return sorted(
            (i for i in self.items.values() if i["list_id"] == list_id),
            key=sort_key,
        )


def find_device(
    hass: HomeAssistant, entry: ListMyLifeConfigEntry, identifier: str
) -> dr.DeviceEntry | None:
    """The device of this account with our identifier."""
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if (DOMAIN, identifier) in device.identifiers:
            return device
    return None


def _parse_time(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


def sort_key(item: dict[str, Any]) -> float:
    """Order of the app: `sort` ascending; without it newest first (-added_at in ms)."""
    if item.get("sort") is not None:
        return float(item["sort"])
    added = _parse_time(item.get("added_at"))
    return -added.timestamp() * 1000 if added else 0.0


def next_monday_utc(now: datetime) -> datetime:
    """Start of the next calendar week (Monday 00:00 UTC), when Free calls come back."""
    now = now.astimezone(UTC)
    days = 7 - now.weekday()
    return (now + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)


def poll_interval(account: dict[str, Any], now: datetime) -> timedelta:
    """Every call counts: poll each minute on Pro and in the free 30 days, else twice a day."""
    if account.get("status") == "pro":
        return FAST_INTERVAL
    free_until = _parse_time(account.get("api_free_until"))
    if free_until is None or now < free_until:
        return FAST_INTERVAL
    return SLOW_INTERVAL


class ListMyLifeCoordinator(DataUpdateCoordinator[ListMyLifeData]):
    """One `POST /v1/sync` per update, with the cursor of the last one."""

    config_entry: ListMyLifeConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ListMyLifeConfigEntry, client: ListMyLifeClient
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=FAST_INTERVAL,
        )
        self.client = client
        self._cursor: str | None = None
        # One call at a time: an update answered before a change must not arrive after it and put
        # the old state back.
        self._lock = asyncio.Lock()
        self._data = ListMyLifeData()
        self.paused_until: datetime | None = None

    @property
    def is_slow(self) -> bool:
        """Free plan after the free 30 days: only twice a day."""
        return self.update_interval == SLOW_INTERVAL

    async def _async_update_data(self) -> ListMyLifeData:
        now = dt_util.utcnow()
        if self.paused_until and now < self.paused_until:
            # Calls are used up until Monday: keep what we have, ask nobody.
            return self._data
        try:
            async with self._lock:
                answer = await self.client.sync(self._cursor)
        except ListMyLifeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ListMyLifeLimitError as err:
            if err.limit == "api_calls":
                self._pause(now)
                return self._data
            raise UpdateFailed(str(err)) from err
        except ListMyLifeError as err:
            raise UpdateFailed(str(err)) from err
        self._clear_pause()
        self._merge(answer)
        self.update_interval = poll_interval(self._data.account, now)
        return self._data

    def _merge(self, answer: dict[str, Any]) -> None:
        data = self._data
        data.account = answer.get("account") or data.account
        for lst in answer.get("lists") or []:
            if lst.get("deleted"):
                data.lists.pop(lst["id"], None)
            else:
                data.lists[lst["id"]] = lst
        for item in answer.get("items") or []:
            if item.get("deleted"):
                data.items.pop(item["id"], None)
            else:
                data.items[item["id"]] = item
        if (ids := answer.get("list_ids")) is not None:
            keep = set(ids)
            for list_id in list(data.lists):
                if list_id not in keep:
                    data.lists.pop(list_id)
            for item_id, item in list(data.items.items()):
                if item["list_id"] not in keep:
                    data.items.pop(item_id)
        self._merge_costs(answer)
        self._cursor = answer.get("cursor") or self._cursor

    def _merge_costs(self, answer: dict[str, Any]) -> None:
        data = self._data
        data.cost_summary = answer.get("cost_summary")
        if data.cost_summary is None:
            # Not allowed (any more). Once allowed again, all of them come from the start.
            data.costs.clear()
            return
        for cost in answer.get("costs") or []:
            if cost.get("deleted"):
                data.costs.pop(cost["id"], None)
            else:
                data.costs[cost["id"]] = cost

    def _pause(self, now: datetime) -> None:
        self.paused_until = next_monday_utc(now)
        # Ask again right after the new week started.
        self.update_interval = max(self.paused_until - now, timedelta(minutes=1))
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_CALLS_USED_UP,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_CALLS_USED_UP,
            translation_placeholders={
                "until": dt_util.as_local(self.paused_until).strftime("%Y-%m-%d %H:%M")
            },
        )

    def _clear_pause(self) -> None:
        if self.paused_until is not None:
            self.paused_until = None
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_CALLS_USED_UP)

    async def async_change[T](self, call: Awaitable[T]) -> T:
        """Run a change and turn API errors into messages for the user."""
        try:
            async with self._lock:
                return await call
        except ListMyLifeLimitError as err:
            if err.limit == "api_calls":
                # Stop polling until Monday too.
                self._pause(dt_util.utcnow())
            key, cause = "limit_reached", err
        except ListMyLifeCostsOffError as err:
            key, cause = "costs_off", err
        except ListMyLifeError as err:
            key, cause = "api_error", err
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders={"message": str(cause)},
        ) from cause

    def apply_item(self, item: dict[str, Any]) -> None:
        """Show an item the API returned after a change, without another call."""
        if item.get("deleted"):
            self._data.items.pop(item["id"], None)
        else:
            self._data.items[item["id"]] = item
        self.async_set_updated_data(self._data)

    async def async_apply_cost(self, answer: dict[str, Any]) -> None:
        """Show a saved cost at once. The answer has the sums per month, the groups follow here."""
        data = self._data
        if data.cost_summary is None:
            # Allowed in the app since the last update: fetch all of them.
            await self.async_request_refresh()
            return
        cost = {k: v for k, v in answer.items() if k not in ("already_exists", "currency", "month")}
        data.costs[cost["id"]] = cost
        data.cost_summary = {
            "currency": answer["currency"],
            "month": answer["month"],
            "groups": {
                group: round(sum((c["per_month"] for c in data.costs_of(kind)), 0.0), 2)
                for group, kind in COST_GROUPS.items()
            },
        }
        self.async_set_updated_data(data)

    def remove_items(self, item_ids: list[str]) -> None:
        """Forget deleted items locally."""
        for item_id in item_ids:
            self._data.items.pop(item_id, None)
        self.async_set_updated_data(self._data)
