"""Fixtures."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.listmylife.const import API_BASE, CONF_TOKEN, DOMAIN

ACCOUNT_ID = "0193aaaa-0000-7000-8000-000000000001"
SHOP_LIST = "0193aaaa-0000-7000-8000-0000000000a1"
TODO_LIST = "0193aaaa-0000-7000-8000-0000000000a2"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/ in every test."""


def item(item_id: str, list_id: str, name: str, **extra: Any) -> dict[str, Any]:
    """An item as the API sends it."""
    return {
        "id": item_id,
        "list_id": list_id,
        "name": name,
        "note": None,
        "done": False,
        "done_at": None,
        "sort": None,
        "due_date": None,
        "due_time": None,
        "remind_offset_min": None,
        "remind_for": None,
        "repeat": None,
        "repeat_days": None,
        "added_at": "2026-12-18T08:00:00Z",
        "deleted": False,
        **extra,
    }


def sync_answer(**account: Any) -> dict[str, Any]:
    """A full first sync."""
    return {
        "cursor": "100",
        "account": {
            "account_id": ACCOUNT_ID,
            "status": "free",
            "api_free_until": "2099-01-01T00:00:00Z",
            **account,
        },
        "lists": [
            {"id": SHOP_LIST, "kind": "food", "name": "Einkauf", "deleted": False},
            {"id": TODO_LIST, "kind": "todo", "name": "To-do", "deleted": False},
        ],
        "items": [
            item("i1", SHOP_LIST, "Milch", added_at="2026-12-18T08:00:00Z"),
            item("i2", SHOP_LIST, "Brot", added_at="2026-12-18T09:00:00Z"),
            item(
                "t1",
                TODO_LIST,
                "Müll raus",
                due_date="2026-12-18",
                due_time="19:00",
                repeat="weekly",
            ),
        ],
        "list_ids": [SHOP_LIST, TODO_LIST],
    }


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A connected account."""
    return MockConfigEntry(
        domain=DOMAIN, unique_id=ACCOUNT_ID, title="ListMyLife", data={CONF_TOKEN: "secret-key"}
    )


SYNC_URL = f"{API_BASE}/v1/sync"
