"""Constants for the ListMyLife integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "listmylife"
API_BASE: Final = "https://listmylife-api.cloud.hyggecraftery.com"
PROVIDER: Final = "homeassistant"
# What this version understands. Costs only come if the user allows them for the connection in the
# app, and they come with the same call as the lists.
FEATURES: Final = ["costs"]

CONF_TOKEN: Final = "token"
CONF_CODE: Final = "code"

# Every call counts against the Free plan (30 days unlimited after the first
# connection, then 25 calls per week). Poll often only while that is free.
FAST_INTERVAL: Final = timedelta(minutes=1)
SLOW_INTERVAL: Final = timedelta(hours=12)

ISSUE_CALLS_USED_UP: Final = "api_calls_used_up"
