"""Small client for the ListMyLife API."""

from __future__ import annotations

from typing import Any

import aiohttp

from .const import API_BASE, FEATURES, PROVIDER


class ListMyLifeError(Exception):
    """Any API failure."""


class ListMyLifeConnectionError(ListMyLifeError):
    """Network problem or server error (5xx)."""


class ListMyLifeAuthError(ListMyLifeError):
    """The key is no longer valid (401)."""


class ListMyLifeNotFoundError(ListMyLifeError):
    """Unknown, used or expired code, or an item that is gone (404)."""


class ListMyLifeCostsOffError(ListMyLifeError):
    """The user has not allowed costs for this connection in the app (403 `costs_off`)."""


class ListMyLifeRateLimitError(ListMyLifeError):
    """Too many wrong codes (429)."""


class ListMyLifeLimitError(ListMyLifeError):
    """A Free plan limit (402), `limit` names which one."""

    def __init__(self, limit: str | None, message: str) -> None:
        """Keep the limit name."""
        super().__init__(message)
        self.limit = limit


class ListMyLifeClient:
    """Calls the API with the key of this Home Assistant connection."""

    def __init__(
        self, session: aiohttp.ClientSession, token: str | None = None, base: str = API_BASE
    ) -> None:
        """Set up the client."""
        self._session = session
        self._token = token
        self._base = base.rstrip("/")

    async def _request(
        self, method: str, path: str, json: dict[str, Any] | None = None, auth: bool = True
    ) -> Any:
        headers = {"Accept": "application/json"}
        if auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            async with self._session.request(
                method,
                f"{self._base}{path}",
                json=json,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status == 204:
                    return None
                try:
                    body = await resp.json(content_type=None)
                except ValueError:
                    body = None
                if resp.status < 400:
                    return body
                error = body if isinstance(body, dict) else {}
                message = str(error.get("message") or f"HTTP {resp.status}")
                if resp.status == 401:
                    raise ListMyLifeAuthError(message)
                if resp.status == 402:
                    raise ListMyLifeLimitError(error.get("limit"), message)
                if error.get("error") == "costs_off":
                    raise ListMyLifeCostsOffError(message)
                if resp.status == 404:
                    raise ListMyLifeNotFoundError(message)
                if resp.status == 429:
                    raise ListMyLifeRateLimitError(message)
                if resp.status >= 500:
                    raise ListMyLifeConnectionError(message)
                raise ListMyLifeError(message)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ListMyLifeConnectionError(str(err)) from err

    async def redeem_code(self, code: str) -> dict[str, Any]:
        """Trade the 6-digit code from the app for a key of its own."""
        result = await self._request(
            "POST",
            "/v1/connect-codes/redeem",
            {"code": code, "provider": PROVIDER},
            auth=False,
        )
        self._token = result["token"]
        return result

    async def me(self) -> dict[str, Any]:
        """Account status (counts as one call)."""
        return await self._request("GET", "/v1/me")

    async def sync(self, cursor: str | None) -> dict[str, Any]:
        """Everything changed since `cursor` (lists, items, costs), in one call."""
        body: dict[str, Any] = {"changes": [], "features": FEATURES}
        if cursor:
            body["cursor"] = cursor
        return await self._request("POST", "/v1/sync", body)

    async def create_item(self, list_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Add an item; the server guesses the department."""
        return await self._request("POST", f"/v1/lists/{list_id}/items", data)

    async def update_item(self, item_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Change fields of an item."""
        return await self._request("PATCH", f"/v1/items/{item_id}", data)

    async def delete_item(self, item_id: str) -> None:
        """Delete an item."""
        await self._request("DELETE", f"/v1/items/{item_id}")

    async def set_cost(self, data: dict[str, Any]) -> dict[str, Any]:
        """Add a cost, or change the fields sent on the one that has this name already."""
        return await self._request("POST", "/v1/costs", {**data, "on_existing": "update"})
