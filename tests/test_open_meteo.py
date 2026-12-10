import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch
import asyncio
import httpx
from zoneinfo import ZoneInfo

from axpert_platform.backend.open_meteo import OpenMeteoForecastService
from axpert_platform.backend.weather import WeatherForecastError


def fixtures():
    place = {"results": [{"name": "Pernik", "country": "Bulgaria", "country_code": "BG",
                           "admin1": "Pernik", "latitude": 42.6, "longitude": 23.0}]}
    times = [f"2026-09-26T{hour:02}:00" for hour in range(24)]
    forecast = {"daily": {"time": ["2026-09-26"], "sunshine_duration": [7200]},
                "hourly": {"time": times, "cloud_cover": [80] * 24, "precipitation_probability": [20] * 24}}
    return place, forecast


class OpenMeteoTests(unittest.IsolatedAsyncioTestCase):
    def args(self):
        return dict(location="Pernik, Bulgaria", now_local=datetime(2026, 9, 25, 23, tzinfo=ZoneInfo("Europe/Sofia")),
                    cloud_threshold=70, precipitation_threshold=60, sunshine_threshold=3)

    async def test_conversion_timezone_cache_and_forced_refresh(self):
        fetch = AsyncMock(side_effect=[*fixtures(), *fixtures()])
        service = OpenMeteoForecastService(fetch_json=fetch)
        result = await service.evaluate(**self.args())
        self.assertEqual(result["provider"], "open-meteo")
        self.assertEqual(result["sunshine_hours"], 2)
        self.assertEqual(result["average_daylight_cloud_percent"], 80)
        self.assertTrue(result["should_charge"])
        self.assertIn("timezone=Europe%2FSofia", result["request_url"])
        self.assertEqual((await service.evaluate(**self.args()))["source"], "cache")
        self.assertEqual(fetch.await_count, 2)
        await service.evaluate(**self.args(), force_refresh=True)
        self.assertEqual(fetch.await_count, 4)

    async def test_before_six_uses_today_and_good_weather_skips(self):
        place, raw = fixtures()
        raw["daily"]["sunshine_duration"] = [28800]
        raw["hourly"]["cloud_cover"] = [10] * 24
        args = self.args()
        args["now_local"] = datetime(2026, 9, 26, 1, tzinfo=ZoneInfo("Europe/Sofia"))
        result = await OpenMeteoForecastService(fetch_json=AsyncMock(side_effect=[place, raw])).evaluate(**args)
        self.assertEqual(result["target_date"], "2026-09-26")
        self.assertFalse(result["should_charge"])

    async def test_missing_null_and_wrong_day_forecasts_fail(self):
        for bad in (None, float("nan"), 101):
            place, raw = fixtures()
            raw["hourly"]["cloud_cover"][12] = bad
            with self.assertRaises(WeatherForecastError):
                await OpenMeteoForecastService(fetch_json=AsyncMock(side_effect=[place, raw])).evaluate(**self.args())
        args = self.args()
        args["now_local"] = datetime(2026, 9, 27, 23, tzinfo=ZoneInfo("Europe/Sofia"))
        with self.assertRaisesRegex(WeatherForecastError, "requested forecast date"):
            await OpenMeteoForecastService(fetch_json=AsyncMock(side_effect=fixtures())).evaluate(**args)

    async def test_ambiguous_or_missing_location_fails_without_forecast_call(self):
        place, _ = fixtures()
        for results in ([], place["results"] * 2):
            fetch = AsyncMock(return_value={"results": results})
            with self.assertRaisesRegex(WeatherForecastError, "ambiguous"):
                await OpenMeteoForecastService(fetch_json=fetch).evaluate(**self.args())
            self.assertEqual(fetch.await_count, 1)

    async def test_forecast_failure_reports_forecast_not_geocoding_url(self):
        place, _ = fixtures()
        async def fetch(url):
            if "geocoding-api" in url:
                return place
            httpx.Response(503, request=httpx.Request("GET", url)).raise_for_status()

        with patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock):
            with self.assertRaises(WeatherForecastError) as raised:
                await OpenMeteoForecastService(fetch_json=fetch).evaluate(**self.args())
        self.assertTrue(raised.exception.retryable)
        self.assertIn("https://api.open-meteo.com/v1/forecast?", raised.exception.request_url)
        self.assertIn("hourly=cloud_cover%2Cprecipitation_probability", raised.exception.request_url)

    async def test_shared_evaluation_budget_retains_active_endpoint(self):
        place, _ = fixtures()
        async def fetch(url):
            if "geocoding-api" in url:
                return place
            await asyncio.Event().wait()

        service = OpenMeteoForecastService(fetch_json=fetch)
        service.EVALUATION_TIMEOUT_SECONDS = 0.01
        with self.assertRaises(WeatherForecastError) as raised:
            await service.evaluate(**self.args())
        self.assertTrue(raised.exception.retryable)
        self.assertIn("https://api.open-meteo.com/v1/forecast?", raised.exception.request_url)
