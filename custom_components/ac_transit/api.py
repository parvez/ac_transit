"""Reading AC Transit's web service.

The token travels in the address, so no error raised here may include the
address: Home Assistant writes these errors to its log.
"""

from __future__ import annotations

from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout

BASE_URL = "https://api.actransit.org/transit"
TIMETABLE_PATH = "gtfs/download"
TRIP_UPDATES_PATH = "gtfsrt/tripupdates"
ALERTS_PATH = "gtfsrt/alerts"
VEHICLES_PATH = "gtfsrt/vehicles"
# Small, and needs a valid token: good for checking one.
CHECK_PATH = "gtfs"

MAX_FEED_SIZE = 50 * 1024 * 1024
MAX_TIMETABLE_SIZE = 300 * 1024 * 1024
_CHUNK = 256 * 1024


class ApiError(Exception):
    """AC Transit couldn't be read."""


class ApiAuthError(ApiError):
    """AC Transit refused the token."""


class ACTransitClient:
    """Reads files and feeds with a token."""

    def __init__(self, session: ClientSession, token: str) -> None:
        self._session = session
        self._token = token

    async def async_check_token(self) -> None:
        """Raise ApiAuthError if AC Transit refuses the token."""
        await self._async_read(CHECK_PATH, 30)

    async def async_trip_updates(self) -> bytes:
        """Return the live times of every bus."""
        return await self._async_read(TRIP_UPDATES_PATH, 30)

    async def async_vehicles(self) -> bytes:
        """Return where every bus is."""
        return await self._async_read(VEHICLES_PATH, 30)

    async def async_alerts(self) -> bytes:
        """Return the service alerts."""
        return await self._async_read(ALERTS_PATH, 30)

    async def async_download_timetable(self, path: Path, run_blocking) -> None:
        """Save the timetable to a file. Disk work goes through run_blocking."""
        file = await run_blocking(path.open, "wb")
        try:
            async for chunk in self._async_chunks(
                TIMETABLE_PATH, 300, MAX_TIMETABLE_SIZE
            ):
                await run_blocking(file.write, chunk)
        finally:
            await run_blocking(file.close)

    async def _async_read(self, path: str, timeout: int) -> bytes:
        chunks = [c async for c in self._async_chunks(path, timeout, MAX_FEED_SIZE)]
        return b"".join(chunks)

    async def _async_chunks(self, path: str, timeout: int, limit: int):
        size = 0
        try:
            async with self._session.get(
                f"{BASE_URL}/{path}",
                params={"token": self._token},
                timeout=ClientTimeout(total=timeout),
            ) as response:
                if response.status in (401, 403):
                    raise ApiAuthError(f"AC Transit refused the token for {path}")
                if response.status != 200:
                    raise ApiError(f"AC Transit answered {response.status} for {path}")
                async for chunk in response.content.iter_chunked(_CHUNK):
                    size += len(chunk)
                    if size > limit:
                        raise ApiError(f"AC Transit's answer for {path} is too big")
                    yield chunk
        except TimeoutError:
            raise ApiError(f"AC Transit took too long to answer for {path}") from None
        except ClientError as err:
            # "from None" and only the kind of error: its text has the address.
            raise ApiError(
                f"Couldn't reach AC Transit for {path} ({type(err).__name__})"
            ) from None
