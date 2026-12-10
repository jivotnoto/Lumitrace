import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import AsyncMock, patch

import httpx

from axpert_platform.backend.weather_http import WeatherForecastError, _retry_after, fetch_forecast_json


URL = "https://api.open-meteo.com/v1/forecast?latitude=42.6&longitude=23.0"


def status_error(status, headers=None):
    response = httpx.Response(status, request=httpx.Request("GET", URL), headers=headers,
                              json={"error": True, "reason": "The service is overloaded"})
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        return exc
    raise AssertionError("Expected HTTP error")


class WeatherHttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_get_recovers_from_503_for_both_providers(self):
        client_class = httpx.AsyncClient
        for provider in ["Open-Meteo", "wttr.in"]:
            with self.subTest(provider=provider):
                requests = []

                def handler(request):
                    requests.append(request)
                    return httpx.Response(503 if len(requests) == 1 else 200, json={"ok": True})

                def client(**kwargs):
                    self.assertIsNot(kwargs.get("verify"), False)
                    return client_class(transport=httpx.MockTransport(handler), **kwargs)

                with patch("axpert_platform.backend.weather_http.httpx.AsyncClient", side_effect=client), \
                     patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock) as sleep:
                    result = await fetch_forecast_json(URL, provider=provider)
                self.assertEqual(result, {"ok": True})
                self.assertEqual(len(requests), 2)
                self.assertTrue(all(request.method == "GET" and str(request.url) == URL for request in requests))
                self.assertTrue(all(request.headers["accept"] == "application/json" for request in requests))
                sleep.assert_awaited_once_with(1)

    async def test_persistent_503_is_bounded_and_preserves_actual_url(self):
        fetch = AsyncMock(side_effect=status_error(503))
        with patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaises(WeatherForecastError) as raised:
                await fetch_forecast_json(URL, provider="Open-Meteo", fetch_json=fetch)
        self.assertEqual(fetch.await_count, 3)
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [1, 2])
        self.assertTrue(raised.exception.retryable)
        self.assertEqual(raised.exception.request_url, URL)
        self.assertIn("HTTP 503; the service is overloaded", str(raised.exception))
        self.assertIn("3 attempts", str(raised.exception))
        self.assertNotIn("developer.mozilla", str(raised.exception))

    async def test_long_retry_after_does_not_hammer_provider(self):
        fetch = AsyncMock(side_effect=status_error(429, {"Retry-After": "600"}))
        with patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaises(WeatherForecastError) as raised:
                await fetch_forecast_json(URL, provider="Open-Meteo", fetch_json=fetch)
        fetch.assert_awaited_once()
        sleep.assert_not_awaited()
        self.assertEqual(raised.exception.retry_after_seconds, 600)
        self.assertTrue(raised.exception.retryable)

    async def test_short_retry_after_is_honored(self):
        fetch = AsyncMock(side_effect=[status_error(503, {"Retry-After": "3"}), {"ok": True}])
        with patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock) as sleep:
            self.assertEqual(await fetch_forecast_json(URL, provider="Open-Meteo", fetch_json=fetch), {"ok": True})
        sleep.assert_awaited_once_with(3)

    async def test_permanent_client_error_is_not_retried(self):
        fetch = AsyncMock(side_effect=status_error(400))
        with patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaises(WeatherForecastError) as raised:
                await fetch_forecast_json(URL, provider="Open-Meteo", fetch_json=fetch)
        self.assertFalse(raised.exception.retryable)
        self.assertEqual(fetch.await_count, 1)
        sleep.assert_not_awaited()

    async def test_connection_failure_and_timeout_retry_then_recover(self):
        for error in [httpx.ConnectError("connection failed"), httpx.ReadTimeout("timeout")]:
            with self.subTest(error=type(error).__name__):
                fetch = AsyncMock(side_effect=[error, {"ok": True}])
                with patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock):
                    self.assertEqual(await fetch_forecast_json(URL, provider="wttr.in", fetch_json=fetch), {"ok": True})
                self.assertEqual(fetch.await_count, 2)

    async def test_failed_connection_message_is_distinct_from_http_503(self):
        fetch = AsyncMock(side_effect=httpx.ConnectError("All connection attempts failed"))
        with patch("axpert_platform.backend.weather_http.asyncio.sleep", new_callable=AsyncMock):
            with self.assertRaisesRegex(WeatherForecastError, "wttr.in.*HTTPS connection failed.*3 attempts"):
                await fetch_forecast_json(URL, provider="wttr.in", fetch_json=fetch)

    async def test_bad_data_is_not_retried_or_cached_as_success(self):
        for data in [None, [], {"error": True}]:
            with self.subTest(data=data):
                fetch = AsyncMock(return_value=data)
                with self.assertRaises(WeatherForecastError) as raised:
                    await fetch_forecast_json(URL, provider="Open-Meteo", fetch_json=fetch)
                self.assertFalse(raised.exception.retryable)
                self.assertEqual(fetch.await_count, 1)

    async def test_request_budget_covers_stalled_fetch(self):
        async def stalled(url):
            await asyncio.Event().wait()

        with patch("axpert_platform.backend.weather_http.REQUEST_BUDGET_SECONDS", 0.01):
            with self.assertRaises(WeatherForecastError) as raised:
                await fetch_forecast_json(URL, provider="wttr.in", fetch_json=stalled)
        self.assertTrue(raised.exception.retryable)
        self.assertEqual(raised.exception.request_url, URL)

    async def test_external_cancellation_is_not_converted_to_provider_failure(self):
        started = asyncio.Event()

        async def stalled(url):
            started.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(fetch_forecast_json(URL, provider="wttr.in", fetch_json=stalled))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    def test_retry_after_dates_and_invalid_values(self):
        target = datetime.now(timezone.utc) + timedelta(minutes=10)
        response = httpx.Response(503, headers={"Retry-After": format_datetime(target, usegmt=True)})
        self.assertTrue(590 <= _retry_after(response) <= 600)
        for value in ["nan", "inf", "junk"]:
            self.assertIsNone(_retry_after(httpx.Response(503, headers={"Retry-After": value})))
        self.assertEqual(_retry_after(httpx.Response(503, headers={"Retry-After": "-1"})), 0)
