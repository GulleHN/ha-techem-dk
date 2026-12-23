"""Asynchronous client for the Techem Denmark API."""

from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSession

BASE_URL = "https://techemadmin.dk/api/v2"
_BROWSER_HEADERS = {
    "Origin": "https://app.techem.dk",
    "Referer": "https://app.techem.dk/",
    "Accept": "*/*",
    "Accept-Language": "da,en-GB;q=0.9,en;q=0.8",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "cross-site",
}


class TechemApiError(Exception):
    """Base error for Techem API failures."""


class TechemAuthError(TechemApiError):
    """Authentication was rejected by Techem."""


class TechemConnectionError(TechemApiError):
    """The Techem API could not be reached or returned invalid data."""


class TechemClient:
    """Small async API client; credentials are never included in log output."""

    def __init__(self, session: ClientSession, email: str, password: str) -> None:
        """Initialize the client."""
        self._session = session
        self._email = email
        self._password = password
        self._access_token: str | None = None
        self._login_lock = asyncio.Lock()

    async def async_login(self) -> None:
        """Authenticate and cache the short-lived access token."""
        async with self._login_lock:
            try:
                async with self._session.post(
                    f"{BASE_URL}/auth/token",
                    headers={**_BROWSER_HEADERS, "Content-Type": "application/json"},
                    json={
                        "email": self._email,
                        "password": self._password,
                        "client": "tenant-app",
                    },
                ) as response:
                    if response.status in (401, 403):
                        raise TechemAuthError("Techem rejected the credentials")
                    response.raise_for_status()
                    result = await response.json()
            except TechemAuthError:
                raise
            except (ClientError, TimeoutError, ValueError) as err:
                raise TechemConnectionError("Could not authenticate with Techem") from err

            token = result.get("access_token") if isinstance(result, dict) else None
            if not isinstance(token, str) or not token:
                raise TechemConnectionError("Techem returned no access token")
            self._access_token = token

    async def _async_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
    ) -> Any:
        """Make an authenticated request, retrying once after a rejected token."""
        for attempt in range(2):
            if self._access_token is None:
                await self.async_login()
            headers = {
                **_BROWSER_HEADERS,
                "Authorization": f"Bearer {self._access_token}",
            }
            try:
                async with self._session.request(
                    method, f"{BASE_URL}{path}", headers=headers, params=params
                ) as response:
                    if response.status in (401, 403):
                        self._access_token = None
                        if attempt == 0:
                            await self.async_login()
                            continue
                        raise TechemAuthError("Techem rejected the access token")
                    response.raise_for_status()
                    return await response.json()
            except TechemAuthError:
                raise
            except ClientResponseError as err:
                raise TechemConnectionError(
                    f"Techem returned HTTP {err.status} for {path}"
                ) from err
            except (ClientError, TimeoutError, ValueError) as err:
                raise TechemConnectionError(f"Could not request {path}") from err
        raise TechemAuthError("Techem authentication failed")

    async def async_get_tenancies(self) -> list[dict[str, Any]]:
        """Return the user's tenancies when the endpoint is available."""
        payload = await self._async_request("GET", "/tenancies")
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            items = payload.get("results", payload.get("tenancies", []))
            if isinstance(items, list):
                return [item for item in items if isinstance(item, dict)]
        raise TechemConnectionError("Techem returned an unexpected tenancy response")

    async def async_get_meters(self, tenancy_id: str) -> list[dict[str, Any]]:
        """Return meters for a tenancy."""
        payload = await self._async_request(
            "GET", "/meters", params={"tenancy": tenancy_id, "limit": 1000}
        )
        if isinstance(payload, dict):
            meters = payload.get("results", [])
            if isinstance(meters, list):
                return [item for item in meters if isinstance(item, dict)]
        raise TechemConnectionError("Techem returned an unexpected meter response")

    async def async_get_consumption(
        self, tenancy_id: str, from_date: str, to_date: str
    ) -> dict[str, Any]:
        """Return daily, room-grouped HCA consumption."""
        payload = await self._async_request(
            "GET",
            "/consumption",
            params={
                "tenancy": tenancy_id,
                "quantity": "hca",
                "from_date": from_date,
                "to_date": to_date,
                "resolution": "day",
                "group_by": "room",
            },
        )
        if not isinstance(payload, dict):
            raise TechemConnectionError("Techem returned an unexpected consumption response")
        return payload
