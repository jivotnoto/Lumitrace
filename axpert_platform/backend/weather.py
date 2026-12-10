from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import quote

from .weather_http import WeatherForecastError, fetch_forecast_json


WTTR_BASE_URL = "https://wttr.in"

# Regional centres, larger towns, and commonly used larger villages/resorts.
# The UI also supports a custom Bulgarian settlement for places not listed here.
BULGARIAN_WEATHER_LOCATIONS = (
    ("Regional centre", "Sofia"),
    ("Regional centre", "Plovdiv"),
    ("Regional centre", "Varna"),
    ("Regional centre", "Burgas"),
    ("Regional centre", "Ruse"),
    ("Regional centre", "Stara Zagora"),
    ("Regional centre", "Pleven"),
    ("Regional centre", "Sliven"),
    ("Regional centre", "Dobrich"),
    ("Regional centre", "Shumen"),
    ("Regional centre", "Pernik"),
    ("Regional centre", "Haskovo"),
    ("Regional centre", "Yambol"),
    ("Regional centre", "Pazardzhik"),
    ("Regional centre", "Blagoevgrad"),
    ("Regional centre", "Veliko Tarnovo"),
    ("Regional centre", "Vratsa"),
    ("Regional centre", "Gabrovo"),
    ("Regional centre", "Kardzhali"),
    ("Regional centre", "Kyustendil"),
    ("Regional centre", "Montana"),
    ("Regional centre", "Lovech"),
    ("Regional centre", "Silistra"),
    ("Regional centre", "Razgrad"),
    ("Regional centre", "Targovishte"),
    ("Regional centre", "Smolyan"),
    ("Regional centre", "Vidin"),
    ("Larger town", "Asenovgrad"),
    ("Larger town", "Kazanlak"),
    ("Larger town", "Dimitrovgrad"),
    ("Larger town", "Dupnitsa"),
    ("Larger town", "Gorna Oryahovitsa"),
    ("Larger town", "Petrich"),
    ("Larger town", "Samokov"),
    ("Larger town", "Sandanski"),
    ("Larger town", "Sevlievo"),
    ("Larger town", "Karlovo"),
    ("Larger town", "Velingrad"),
    ("Larger town", "Nova Zagora"),
    ("Larger town", "Troyan"),
    ("Larger town", "Aytos"),
    ("Larger town", "Botevgrad"),
    ("Larger town", "Gotse Delchev"),
    ("Larger town", "Harmanli"),
    ("Larger town", "Karnobat"),
    ("Larger town", "Panagyurishte"),
    ("Larger town", "Svishtov"),
    ("Larger town", "Lom"),
    ("Larger town", "Peshtera"),
    ("Larger town", "Rakovski"),
    ("Larger town", "Chirpan"),
    ("Larger town", "Popovo"),
    ("Larger town", "Kozloduy"),
    ("Larger town", "Radomir"),
    ("Larger town", "Parvomay"),
    ("Larger town", "Berkovitsa"),
    ("Larger town", "Balchik"),
    ("Larger town", "Kavarna"),
    ("Larger town", "Nessebar"),
    ("Larger town", "Pomorie"),
    ("Larger town", "Sozopol"),
    ("Larger town", "Tsarevo"),
    ("Larger town", "Bansko"),
    ("Larger town", "Razlog"),
    ("Larger town", "Kostenets"),
    ("Larger town", "Kostinbrod"),
    ("Larger town", "Elin Pelin"),
    ("Larger town", "Ihtiman"),
    ("Larger town", "Etropole"),
    ("Larger town", "Teteven"),
    ("Larger town", "Tryavna"),
    ("Larger town", "Chepelare"),
    ("Village / resort", "Lozen, Sofia"),
    ("Village / resort", "Bistritsa, Sofia"),
    ("Village / resort", "German, Sofia"),
    ("Village / resort", "Kazichene, Sofia"),
    ("Village / resort", "Novi Han"),
    ("Village / resort", "Gorna Malina"),
    ("Village / resort", "Ravda"),
    ("Village / resort", "Kranevo"),
    ("Village / resort", "Arbanasi"),
    ("Village / resort", "Lozenets, Burgas"),
    ("Village / resort", "Sveti Vlas"),
    ("Village / resort", "Borovets"),
    ("Village / resort", "Pamporovo"),
)


class WttrForecastService:
    def __init__(
        self,
        *,
        timeout_seconds: float = 12.0,
        cache_minutes: int = 30,
        fetch_json: Callable[[str], Awaitable[dict[str, Any]] | dict[str, Any]] | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.cache_ttl = timedelta(minutes=cache_minutes)
        self.fetch_json = fetch_json
        self._cache: dict[str, tuple[datetime, dict[str, Any]]] = {}

    @staticmethod
    def locations() -> list[dict[str, str]]:
        return [
            {
                "group": group,
                "label": name,
                "value": f"{name}, Bulgaria",
            }
            for group, name in BULGARIAN_WEATHER_LOCATIONS
        ]

    @staticmethod
    def request_url(location: str) -> str:
        normalized = WttrForecastService.normalize_location(location)
        return f"{WTTR_BASE_URL}/{quote(normalized, safe='')}?format=j1"

    @staticmethod
    def normalize_location(location: str) -> str:
        normalized = str(location or "").strip()
        if not normalized:
            raise ValueError("Weather location is required")
        if len(normalized) > 120:
            raise ValueError("Weather location must be 120 characters or fewer")
        if any(character in normalized for character in "\r\n\x00"):
            raise ValueError("Weather location contains unsupported characters")
        return normalized

    async def evaluate(
        self,
        *,
        location: str,
        now_local: datetime,
        cloud_threshold: int,
        precipitation_threshold: int,
        sunshine_threshold: float,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        normalized_location = self.normalize_location(location)
        payload, source = await self._payload(normalized_location, force_refresh=force_refresh)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        weather_days = data.get("weather") if isinstance(data, dict) else None
        if not isinstance(weather_days, list) or not weather_days:
            raise WeatherForecastError("wttr.in returned no daily forecast data")

        target_date = now_local.date() if now_local.hour < 6 else now_local.date() + timedelta(days=1)
        day = self._select_forecast_day(weather_days, target_date)
        hourly = day.get("hourly") if isinstance(day, dict) else None
        daylight = [entry for entry in (hourly or []) if self._is_daylight_entry(entry)]
        if not daylight and isinstance(hourly, list):
            daylight = [entry for entry in hourly if isinstance(entry, dict)]

        cloud_values = self._numeric_values(daylight, "cloudcover")
        rain_values = self._numeric_values(daylight, "chanceofrain")
        snow_values = self._numeric_values(daylight, "chanceofsnow")
        precipitation_values = rain_values + snow_values
        sunshine_hours = self._to_float(day.get("sunHour"))

        if not cloud_values and not precipitation_values and sunshine_hours is None:
            raise WeatherForecastError("wttr.in forecast does not contain usable solar-weather metrics")

        average_cloud = round(sum(cloud_values) / len(cloud_values), 1) if cloud_values else None
        maximum_precipitation = round(max(precipitation_values), 1) if precipitation_values else None
        sunshine_hours = round(sunshine_hours, 1) if sunshine_hours is not None else None
        reasons: list[str] = []
        if average_cloud is not None and average_cloud >= cloud_threshold:
            reasons.append(f"daylight cloud cover {average_cloud:.1f}% is at or above {cloud_threshold}%")
        if maximum_precipitation is not None and maximum_precipitation >= precipitation_threshold:
            reasons.append(
                f"rain/snow chance {maximum_precipitation:.1f}% is at or above {precipitation_threshold}%"
            )
        if sunshine_hours is not None and sunshine_hours <= sunshine_threshold:
            reasons.append(f"sunshine {sunshine_hours:.1f} h is at or below {sunshine_threshold:.1f} h")

        resolved_location = self._resolved_location(data) or normalized_location
        return {
            "available": True,
            "provider": "wttr.in",
            "location": normalized_location,
            "resolved_location": resolved_location,
            "request_url": self.request_url(normalized_location),
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "target_date": str(day.get("date") or target_date.isoformat()),
            "description": self._weather_description(daylight),
            "average_daylight_cloud_percent": average_cloud,
            "max_daylight_precipitation_chance_percent": maximum_precipitation,
            "sunshine_hours": sunshine_hours,
            "cloud_threshold_percent": cloud_threshold,
            "precipitation_threshold_percent": precipitation_threshold,
            "sunshine_threshold_hours": sunshine_threshold,
            "should_charge": bool(reasons),
            "decision": "charge" if reasons else "skip",
            "reasons": reasons or ["forecast is above the configured solar-weather thresholds"],
            "source": source,
        }

    async def _payload(self, location: str, *, force_refresh: bool) -> tuple[dict[str, Any], str]:
        cache_key = location.casefold()
        cached = self._cache.get(cache_key)
        now = datetime.now(timezone.utc)
        if not force_refresh and cached and now - cached[0] < self.cache_ttl:
            return cached[1], "cache"

        url = self.request_url(location)
        payload = await fetch_forecast_json(url, provider="wttr.in", fetch_json=self.fetch_json,
                                            timeout_seconds=self.timeout_seconds, follow_redirects=True)
        self._cache[cache_key] = (now, payload)
        return payload, "live"

    @staticmethod
    def _select_forecast_day(weather_days: list[Any], target_date: date) -> dict[str, Any]:
        for item in weather_days:
            if isinstance(item, dict) and str(item.get("date", "")) == target_date.isoformat():
                return item
        future_days = [item for item in weather_days if isinstance(item, dict)]
        if len(future_days) >= 2:
            return future_days[1]
        if future_days:
            return future_days[0]
        raise WeatherForecastError("wttr.in returned no usable forecast day")

    @staticmethod
    def _is_daylight_entry(entry: Any) -> bool:
        if not isinstance(entry, dict):
            return False
        try:
            value = int(str(entry.get("time", "-1")))
        except ValueError:
            return False
        return 600 <= value <= 1800

    @classmethod
    def _numeric_values(cls, entries: list[Any], key: str) -> list[float]:
        values = [cls._to_float(entry.get(key)) for entry in entries if isinstance(entry, dict)]
        return [value for value in values if value is not None]

    @staticmethod
    def _to_float(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _weather_description(entries: list[Any]) -> str:
        if not entries:
            return "Forecast available"
        midpoint = entries[len(entries) // 2]
        descriptions = midpoint.get("weatherDesc") if isinstance(midpoint, dict) else None
        if isinstance(descriptions, list) and descriptions and isinstance(descriptions[0], dict):
            return str(descriptions[0].get("value") or "Forecast available")
        return "Forecast available"

    @staticmethod
    def _resolved_location(data: dict[str, Any]) -> str:
        nearest = data.get("nearest_area")
        if not isinstance(nearest, list) or not nearest or not isinstance(nearest[0], dict):
            return ""
        area = nearest[0]

        def first_value(key: str) -> str:
            values = area.get(key)
            if isinstance(values, list) and values and isinstance(values[0], dict):
                return str(values[0].get("value") or "").strip()
            return ""

        return ", ".join(part for part in [first_value("areaName"), first_value("region"), first_value("country")] if part)
