import unittest
from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from axpert_platform.backend.weather import WeatherForecastError, WttrForecastService


def forecast_payload(*, cloud: str = "80", rain: str = "20", sunshine: str = "6.0") -> dict:
    hourly = [
        {
            "time": str(hour),
            "cloudcover": cloud,
            "chanceofrain": rain,
            "chanceofsnow": "0",
            "weatherDesc": [{"value": "Cloudy"}],
        }
        for hour in [0, 300, 600, 900, 1200, 1500, 1800, 2100]
    ]
    return {
        "nearest_area": [
            {
                "areaName": [{"value": "Sofia"}],
                "region": [{"value": "Sofia-Capital"}],
                "country": [{"value": "Bulgaria"}],
            }
        ],
        "weather": [
            {"date": "2026-09-21", "sunHour": "8.0", "hourly": hourly},
            {"date": "2026-09-22", "sunHour": sunshine, "hourly": hourly},
            {"date": "2026-09-23", "sunHour": "7.0", "hourly": hourly},
        ],
    }


class WttrForecastServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_poor_tomorrow_forecast_requests_encoded_location_and_charges(self) -> None:
        fetch_json = AsyncMock(return_value=forecast_payload(cloud="82", rain="25", sunshine="5.5"))
        service = WttrForecastService(fetch_json=fetch_json)

        result = await service.evaluate(
            location="Veliko Tarnovo, Bulgaria",
            now_local=datetime(2026, 9, 21, 21, 0, tzinfo=ZoneInfo("Europe/Sofia")),
            cloud_threshold=70,
            precipitation_threshold=60,
            sunshine_threshold=3.0,
        )

        self.assertTrue(result["should_charge"])
        self.assertEqual(result["target_date"], "2026-09-22")
        self.assertEqual(result["average_daylight_cloud_percent"], 82.0)
        self.assertIn("Veliko%20Tarnovo%2C%20Bulgaria", fetch_json.await_args.args[0])
        self.assertIn("cloud cover", result["reasons"][0])

    async def test_good_forecast_skips_automatic_charging(self) -> None:
        service = WttrForecastService(
            fetch_json=AsyncMock(return_value=forecast_payload(cloud="20", rain="10", sunshine="8.0"))
        )

        result = await service.evaluate(
            location="Sofia, Bulgaria",
            now_local=datetime(2026, 9, 21, 21, 0, tzinfo=ZoneInfo("Europe/Sofia")),
            cloud_threshold=70,
            precipitation_threshold=60,
            sunshine_threshold=3.0,
        )

        self.assertFalse(result["should_charge"])
        self.assertEqual(result["decision"], "skip")

    async def test_nested_data_payload_is_supported(self) -> None:
        service = WttrForecastService(fetch_json=AsyncMock(return_value={"data": forecast_payload()}))

        result = await service.evaluate(
            location="Sofia, Bulgaria",
            now_local=datetime(2026, 9, 21, 21, 0, tzinfo=ZoneInfo("Europe/Sofia")),
            cloud_threshold=70,
            precipitation_threshold=60,
            sunshine_threshold=3.0,
        )

        self.assertTrue(result["available"])
        self.assertEqual(result["resolved_location"], "Sofia, Sofia-Capital, Bulgaria")

    async def test_invalid_provider_payload_fails_closed(self) -> None:
        service = WttrForecastService(fetch_json=AsyncMock(return_value={"message": "provider unavailable"}))

        with self.assertRaisesRegex(WeatherForecastError, "no daily forecast"):
            await service.evaluate(
                location="Sofia, Bulgaria",
                now_local=datetime(2026, 9, 21, 21, 0, tzinfo=ZoneInfo("Europe/Sofia")),
                cloud_threshold=70,
                precipitation_threshold=60,
                sunshine_threshold=3.0,
            )

    def test_location_catalog_has_customizable_bulgarian_coverage(self) -> None:
        locations = WttrForecastService.locations()

        self.assertGreaterEqual(len(locations), 70)
        self.assertIn("Sofia, Bulgaria", {item["value"] for item in locations})
        self.assertIn("Lozen, Sofia, Bulgaria", {item["value"] for item in locations})


if __name__ == "__main__":
    unittest.main()
