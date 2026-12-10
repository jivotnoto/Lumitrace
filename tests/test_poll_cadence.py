import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from axpert_platform.backend.poller import PollingService, utc_now


class PollCadenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_interval_accounts_for_work_and_never_adds_delay_to_slow_usb(self):
        for duration, expected in [(0.4, 0.6), (3.0, 0.0)]:
            with self.subTest(duration=duration):
                payload = {"collected_at": utc_now().isoformat(), "metrics": {}, "alerts": {}, "stale": False}
                client = Mock()
                client.read_snapshot.return_value.to_dict.return_value = payload
                service = PollingService(client, Mock(), Mock(), Mock(), 1)
                service._last_daily_aggregate_at = utc_now()
                service._evaluate_alert_events = Mock()
                service.get_lifetime_totals = Mock(return_value={})
                service._mqtt_watchdog = Mock()
                service._broadcast = AsyncMock()
                with patch("axpert_platform.backend.poller.monotonic", side_effect=[100, 100 + duration]), \
                     patch("axpert_platform.backend.poller.asyncio.sleep", new_callable=AsyncMock) as sleep:
                    sleep.side_effect = asyncio.CancelledError
                    with self.assertRaises(asyncio.CancelledError):
                        await service._run()
                self.assertAlmostEqual(sleep.await_args.args[0], expected)
                service._broadcast.assert_awaited_once_with(payload)
