import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from axpert_platform.backend.db import Database
from axpert_platform.backend.poller import PollingService
from axpert_platform.core.models import InverterSnapshot


class OnlineBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = Database(self.root / 'live.db')
        self.db.initialize()

    def test_writer_can_commit_between_backup_chunks(self):
        with self.db.connect() as db:
            db.execute('CREATE TABLE bulk (payload BLOB)')
            db.executemany('INSERT INTO bulk VALUES (?)', [(b'x' * 8192,)] * 400)
        writes = []

        def between_chunks(seconds):
            if not writes:
                self.db.set_setting('concurrent_writer', 'preserved')
                writes.append(True)

        with patch('axpert_platform.backend.db.sleep', side_effect=between_chunks):
            self.db.backup_to(self.root / 'copy.db')
        self.assertEqual(writes, [True])
        with sqlite3.connect(self.root / 'copy.db') as copy:
            self.assertEqual(copy.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            # The marker committed after the read snapshot began. The copy is
            # consistent at its start, while the live writer still succeeds.
            self.assertIsNone(copy.execute('SELECT value FROM settings').fetchone())
            self.assertEqual(copy.execute('SELECT COUNT(*) FROM bulk').fetchone()[0], 400)
        self.assertEqual(self.db.get_setting('concurrent_writer'), 'preserved')

    def test_wal_migration_preserves_existing_data(self):
        legacy = self.root / 'legacy.db'
        with sqlite3.connect(legacy) as db:
            db.execute('CREATE TABLE preserved (value TEXT)')
            db.execute("INSERT INTO preserved VALUES ('original')")
        Database(legacy).initialize()
        with sqlite3.connect(legacy) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
            self.assertEqual(db.execute('SELECT value FROM preserved').fetchone()[0], 'original')

    def test_connections_close_without_waiting_for_garbage_collection(self):
        original = sqlite3.connect
        connections = []

        def connect(*args, **kwargs):
            connection = original(*args, **kwargs)
            connections.append(connection)
            return connection

        with patch('axpert_platform.backend.db.sqlite3.connect', side_effect=connect):
            self.db.backup_to(self.root / 'copy.db')
        self.assertEqual(len(connections), 2)
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute('SELECT 1')

    def test_live_destination_is_rejected(self):
        with self.assertRaises(ValueError):
            self.db.backup_to(self.db.path)


class PollingRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Mock()
        self.client = Mock()
        self.client.read_snapshot.side_effect = lambda: InverterSnapshot(metrics={'battery_voltage': 52})
        self.poller = PollingService(self.client, self.db, Mock(), Mock(), 0)
        self.poller._evaluate_alert_events = Mock()
        self.poller._update_daily_aggregate = Mock()
        self.poller.get_lifetime_totals = Mock(return_value={'pv_produced': 5})

    async def asyncTearDown(self):
        await self.poller.stop()

    async def cycles(self, count):
        await self.poller.start()
        async def wait():
            while self.poller.metrics.update.call_count < count:
                await asyncio.sleep(.001)
        await asyncio.wait_for(wait(), 3)

    async def test_repeated_locked_writes_do_not_kill_polling_or_mark_usb_stale(self):
        self.db.store_sample.side_effect = sqlite3.OperationalError('database is locked')
        await self.cycles(3)
        self.assertFalse(self.poller._task.done())
        self.assertFalse(self.poller.latest_snapshot['stale'])
        self.assertIsNone(self.poller.last_error)
        self.assertEqual(self.poller.last_storage_error, 'database is locked')
        self.assertGreaterEqual(self.client.read_snapshot.call_count, 3)

    async def test_storage_recovers_automatically_after_lock_clears(self):
        self.db.store_sample.side_effect = [sqlite3.OperationalError('database is locked'), None, None, None]
        await self.cycles(3)
        await self.poller.stop()
        self.assertIsNone(self.poller.last_storage_error)
        self.assertFalse(self.poller.latest_snapshot['stale'])

    async def test_usb_failure_plus_database_lock_does_not_kill_error_handler(self):
        self.client.read_snapshot.side_effect = OSError('USB disconnected')
        self.db.store_sample.side_effect = sqlite3.OperationalError('database is locked')
        await self.cycles(3)
        self.assertFalse(self.poller._task.done())
        self.assertTrue(self.poller.latest_snapshot['stale'])
        self.assertEqual(self.poller.last_error, 'USB disconnected')

    async def test_publish_failure_does_not_stop_usb_reads(self):
        self.poller.mqtt.publish_snapshot.side_effect = RuntimeError('MQTT failed')
        await self.poller.start()
        async def wait():
            while self.client.read_snapshot.call_count < 4:
                await asyncio.sleep(.001)
        await asyncio.wait_for(wait(), 3)
        self.assertFalse(self.poller._task.done())

    async def test_storage_wait_does_not_block_event_loop_and_live_is_broadcast_first(self):
        import threading
        release = threading.Event()
        entered = threading.Event()
        def store(**kwargs):
            entered.set()
            release.wait(2)
        self.db.store_sample.side_effect = store
        queue = self.poller.subscribe()
        try:
            await self.poller.start()
            payload = await asyncio.wait_for(queue.get(), .5)
            self.assertFalse(payload['stale'])
            await asyncio.sleep(.02)
            self.assertTrue(entered.is_set())
            self.assertFalse(self.poller._task.done())
        finally:
            release.set()
