"""Keeps the lists and items of one ListMyLife account up to date."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    ListMyLifeAuthError,
    ListMyLifeClient,
    ListMyLifeError,
    ListMyLifeLimitError,
)
from .const import DOMAIN, FAST_INTERVAL, ISSUE_CALLS_USED_UP, SLOW_INTERVAL

_LOGGER = logging.getLogger(__name__)

type ListMyLifeConfigEntry = ConfigEntry[ListMyLifeCoordinator]


@dataclass
class ListMyLifeData:
    """Everything the entities show."""

    account: dict[str, Any] = field(default_factory=dict)
    lists: dict[str, dict[str, Any]] = field(default_factory=dict)
    items: dict[str, dict[str, Any]] = field(default_factory=dict)

    def items_of(self, list_id: str) -> list[dict[str, Any]]:
        """Open and done items of a list, in the order of the app."""
        return sorted(
            (i for i in self.items.values() if i["list_id"] == list_id),
            key=sort_key,
        )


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
        self._cursor = answer.get("cursor") or self._cursor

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

    def handle_limit(self, err: ListMyLifeLimitError) -> None:
        """A write hit the weekly limit: stop polling until Monday too."""
        if err.limit == "api_calls":
            self._pause(dt_util.utcnow())

    def apply_item(self, item: dict[str, Any]) -> None:
        """Show an item the API returned after a change, without another call."""
        if item.get("deleted"):
            self._data.items.pop(item["id"], None)
        else:
            self._data.items[item["id"]] = item
        self.async_set_updated_data(self._data)

    def remove_items(self, item_ids: list[str]) -> None:
        """Forget deleted items locally."""
        for item_id in item_ids:
            self._data.items.pop(item_id, None)
        self.async_set_updated_data(self._data)
