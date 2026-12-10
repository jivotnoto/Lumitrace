"""Bounded, GET-only recovery for the fixed weather-provider endpoints."""
from __future__ import annotations

import asyncio
import inspect
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx


MAX_ATTEMPTS = 3
MAX_INLINE_RETRY_SECONDS = 5.0
REQUEST_BUDGET_SECONDS = 25.0
TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503, 504}


class WeatherForecastError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False,
                 retry_after_seconds: float | None = None, request_url: str | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        self.request_url = request_url


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            target = parsedate_to_datetime(value)
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            seconds = (target - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0.0, min(seconds, 86400.0)) if math.isfinite(seconds) else None


async def fetch_forecast_json(url: str, *, provider: str, fetch_json=None,
                              timeout_seconds: float = 12.0, follow_redirects: bool = False):
    try:
        async with asyncio.timeout(REQUEST_BUDGET_SECONDS):
            return await _fetch(url, provider, fetch_json, timeout_seconds, follow_redirects)
    except TimeoutError as exc:
        raise WeatherForecastError(f"{provider} request timed out; the provider may be temporarily unavailable.",
                                   retryable=True, request_url=url) from exc


async def _fetch(url, provider, fetch_json, timeout_seconds, follow_redirects):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            if fetch_json is not None:
                result = fetch_json(url)
                data = await result if inspect.isawaitable(result) else result
            else:
                async with httpx.AsyncClient(
                    timeout=timeout_seconds, follow_redirects=follow_redirects,
                    headers={"User-Agent": "Volmon/1.0 weather-aware charging", "Accept": "application/json"},
                ) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                    data = response.json()
            if not isinstance(data, dict) or data.get("error"):
                raise ValueError("invalid provider response")
            return data
        except httpx.HTTPError as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            retryable = status in TRANSIENT_HTTP_STATUSES or isinstance(exc, httpx.TransportError)
            retry_after = _retry_after(exc.response) if isinstance(exc, httpx.HTTPStatusError) else None
            delay = retry_after if retry_after is not None else 2 ** (attempt - 1)
            if retryable and attempt < MAX_ATTEMPTS and delay <= MAX_INLINE_RETRY_SECONDS:
                await asyncio.sleep(delay)
                continue
            condition = (f"HTTP {status}" if status is not None else "request timed out"
                         if isinstance(exc, httpx.TimeoutException) else "HTTPS connection failed")
            detail = ""
            if status is not None:
                try:
                    if exc.response.json().get("reason") == "The service is overloaded":
                        detail = "; the service is overloaded"
                except (ValueError, AttributeError):
                    pass
            message = (f"{provider} {'temporarily unavailable' if retryable else 'request failed'} "
                       f"({condition}{detail}) after {attempt} attempt{'s' if attempt != 1 else ''}.")
            raise WeatherForecastError(message, retryable=retryable,
                                       retry_after_seconds=retry_after, request_url=url) from exc
        except (ValueError, TypeError) as exc:
            raise WeatherForecastError(f"{provider} returned invalid forecast data: {exc}", request_url=url) from exc
