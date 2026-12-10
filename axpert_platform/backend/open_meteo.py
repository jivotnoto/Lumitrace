from __future__ import annotations

import asyncio
import math
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from .weather import WeatherForecastError, WttrForecastService
from .weather_http import fetch_forecast_json


class OpenMeteoForecastService:
    """Adapt Open-Meteo to the shared daylight thresholds without inverter access."""

    EVALUATION_TIMEOUT_SECONDS = 25.0

    def __init__(self, fetch_json=None):
        self.fetch_json = fetch_json
        self._cache = {}

    @staticmethod
    def request_url(location: str) -> str:
        name = WttrForecastService.normalize_location(location).split(",")[0].strip()
        return "https://geocoding-api.open-meteo.com/v1/search?" + urlencode(
            {"name": name, "count": 100, "language": "en", "format": "json", "countryCode": "BG"}
        )

    async def _get(self, url):
        return await fetch_forecast_json(url, provider="Open-Meteo", fetch_json=self.fetch_json)

    @staticmethod
    def _number(value, low, high):
        if isinstance(value, bool):
            raise ValueError("invalid forecast number")
        value = float(value)
        if not math.isfinite(value) or not low <= value <= high:
            raise ValueError("forecast value out of range")
        return value

    async def evaluate(self, **kwargs):
        request = {"url": None}
        try:
            # Geocoding, retries and forecast share one budget. Never let a
            # struggling provider stall the automation loop indefinitely.
            async with asyncio.timeout(self.EVALUATION_TIMEOUT_SECONDS):
                return await self._evaluate(request, **kwargs)
        except TimeoutError as exc:
            raise WeatherForecastError("Open-Meteo request timed out; the provider may be temporarily unavailable.",
                                       retryable=True, request_url=request["url"]) from exc

    async def _evaluate(self, request, **kwargs):
        location = WttrForecastService.normalize_location(kwargs["location"])
        now_local = kwargs["now_local"]
        tz = getattr(now_local.tzinfo, "key", None) or "Europe/Sofia"
        key = (location.casefold(), tz)
        now = datetime.now(timezone.utc)
        cached = self._cache.get(key)
        source = "live"
        if not kwargs.get("force_refresh") and cached and now - cached[0] < timedelta(minutes=30):
            _, payload, resolved, url = cached
            source = "cache"
        else:
            url = self.request_url(location)
            request["url"] = url
            try:
                geocoding = await self._get(url)
                candidates = [item for item in geocoding.get("results", [])
                              if isinstance(item, dict) and item.get("country_code") == "BG"]
                parts = [part.strip().casefold() for part in location.split(",")]
                regions = [part for part in parts[1:] if part not in {"bulgaria", "bg", "българия"}]
                if regions:
                    candidates = [item for item in candidates if all(
                        any(region in str(item.get(field, "")).casefold() for field in ("admin1", "admin2", "admin3", "admin4"))
                        for region in regions)]
                if len(candidates) != 1:
                    raise ValueError("location not found or ambiguous; enter settlement and region, Bulgaria")
                place = candidates[0]
                latitude = self._number(place["latitude"], -90, 90)
                longitude = self._number(place["longitude"], -180, 180)
                resolved = ", ".join(str(place[field]) for field in ("name", "admin1", "country") if place.get(field))
                url = "https://api.open-meteo.com/v1/forecast?" + urlencode({
                    "latitude": latitude, "longitude": longitude, "timezone": tz,
                    "hourly": "cloud_cover,precipitation_probability",
                    "daily": "sunshine_duration", "forecast_days": 3,
                })
                request["url"] = url
                raw = await self._get(url)
                hourly, daily = raw["hourly"], raw["daily"]
                times = hourly["time"]
                if not times or any(len(hourly[field]) != len(times) for field in ("cloud_cover", "precipitation_probability")):
                    raise ValueError("incomplete hourly forecast")
                if len(daily["time"]) != len(daily["sunshine_duration"]):
                    raise ValueError("incomplete sunshine forecast")
                days = []
                for day, seconds in zip(daily["time"], daily["sunshine_duration"]):
                    entries = []
                    for index, timestamp in enumerate(times):
                        dt = datetime.fromisoformat(timestamp)
                        if dt.date().isoformat() == day and 6 <= dt.hour <= 18:
                            entries.append({"time": dt.hour * 100,
                                            "cloudcover": self._number(hourly["cloud_cover"][index], 0, 100),
                                            "chanceofrain": self._number(hourly["precipitation_probability"][index], 0, 100)})
                    if not entries:
                        raise ValueError("missing daylight forecast")
                    days.append({"date": day, "sunHour": self._number(seconds, 0, 86400) / 3600, "hourly": entries})
                payload = {"weather": days}
                self._cache[key] = (now, payload, resolved, url)
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise WeatherForecastError(f"Open-Meteo forecast unavailable: {exc}", request_url=url) from exc

        target = now_local.date() if now_local.hour < 6 else now_local.date() + timedelta(days=1)
        if not any(day["date"] == target.isoformat() for day in payload["weather"]):
            raise WeatherForecastError("Open-Meteo is missing the requested forecast date", request_url=url)
        # Reuse the same OR thresholds and daylight aggregation for both providers.
        evaluator = WttrForecastService(fetch_json=lambda _: payload)
        result = await evaluator.evaluate(**kwargs)
        return {**result, "provider": "open-meteo", "resolved_location": resolved,
                "request_url": url, "source": source, "description": "Open-Meteo daylight forecast"}
