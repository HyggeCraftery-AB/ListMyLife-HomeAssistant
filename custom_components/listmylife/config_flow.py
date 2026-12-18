"""Connect Home Assistant with the 6-digit code from the ListMyLife app."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import voluptuous as vol

from .api import (
    ListMyLifeClient,
    ListMyLifeConnectionError,
    ListMyLifeError,
    ListMyLifeLimitError,
    ListMyLifeNotFoundError,
    ListMyLifeRateLimitError,
)
from .const import CONF_CODE, CONF_TOKEN, DOMAIN

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema({vol.Required(CONF_CODE): str})


def clean_code(raw: str) -> str | None:
    """Spaces and dashes are fine ("123 456"), it must be 6 digits."""
    code = "".join(c for c in raw if not c.isspace() and c != "-")
    return code if len(code) == 6 and code.isdigit() else None


class ListMyLifeConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry per ListMyLife account."""

    VERSION = 1

    async def _redeem(self, raw: str) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """Trade the code for a key and read the account. Returns (result, errors)."""
        code = clean_code(raw)
        if code is None:
            return None, {CONF_CODE: "invalid_format"}
        client = ListMyLifeClient(async_get_clientsession(self.hass))
        try:
            key = await client.redeem_code(code)
            me = await client.me()
        except ListMyLifeNotFoundError:
            return None, {CONF_CODE: "invalid_code"}
        except ListMyLifeRateLimitError:
            return None, {"base": "too_many_tries"}
        except ListMyLifeLimitError as err:
            if err.limit == "api_keys":
                return None, {"base": "connection_limit"}
            return None, {"base": "calls_used_up"}
        except ListMyLifeConnectionError:
            return None, {"base": "cannot_connect"}
        except ListMyLifeError:
            _LOGGER.exception("Unexpected answer while connecting")
            return None, {"base": "unknown"}
        return {"token": key["token"], "account_id": me["account_id"]}, {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the code from the app."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result, errors = await self._redeem(user_input[CONF_CODE])
            if result:
                await self.async_set_unique_id(result["account_id"])
                self._abort_if_unique_id_configured(updates={CONF_TOKEN: result["token"]})
                return self.async_create_entry(
                    title="ListMyLife", data={CONF_TOKEN: result["token"]}
                )
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The key was removed in the app or expired."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new code."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result, errors = await self._redeem(user_input[CONF_CODE])
            if result:
                await self.async_set_unique_id(result["account_id"])
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates={CONF_TOKEN: result["token"]}
                )
        return self.async_show_form(step_id="reauth_confirm", data_schema=SCHEMA, errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect again with a new code (same account)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result, errors = await self._redeem(user_input[CONF_CODE])
            if result:
                await self.async_set_unique_id(result["account_id"])
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(), data_updates={CONF_TOKEN: result["token"]}
                )
        return self.async_show_form(step_id="reconfigure", data_schema=SCHEMA, errors=errors)
