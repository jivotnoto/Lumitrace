from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any

from bleak import BleakClient

from .db import Database

DEFAULT_LOOP_SECONDS = 2


class BmsBluetoothService:
    def __init__(self, db: Database):
        self.db = db
        self.latest_payload: dict[str, Any] | None = None
        self.last_error: str | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="axpert-bms-bluetooth")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        while True:
            loop_seconds = DEFAULT_LOOP_SECONDS
            try:
                config = self._load_bms_config()
                loop_seconds = max(1, int(config.get("poll_interval_seconds", DEFAULT_LOOP_SECONDS) or DEFAULT_LOOP_SECONDS))
                enabled = bool(config.get("enabled"))
                transport = str(config.get("transport") or "").lower()
                address = str(config.get("bluetooth_address") or "").strip()
                if not enabled or transport != "bluetooth" or not address:
                    self.latest_payload = None
                    self.last_error = None
                    await asyncio.sleep(loop_seconds)
                    continue

                payload = await self._poll_once(address)
                if payload is None:
                    self.last_error = "No supported BLE characteristics or decodable response"
                else:
                    self.latest_payload = {
                        "collected_at": datetime.now(tz=timezone.utc).isoformat(),
                        "address": address,
                        "metrics": payload,
                    }
                    self.last_error = None
            except Exception as exc:
                self.last_error = str(exc)
            await asyncio.sleep(loop_seconds)

    def _load_bms_config(self) -> dict[str, Any]:
        raw = self.db.get_setting("bms_config")
        if not raw:
            return {}
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    async def _poll_once(self, address: str) -> dict[str, Any] | None:
        async with BleakClient(address, timeout=10.0) as client:
            standard = await self._read_standard_battery_metrics(client)
            if standard:
                return standard

            jbd = await self._read_jbd_metrics(client)
            if jbd:
                return jbd
        return None

    async def _read_standard_battery_metrics(self, client: BleakClient) -> dict[str, Any] | None:
        candidate_uuids = [
            "00002a19-0000-1000-8000-00805f9b34fb",
        ]
        metrics: dict[str, Any] = {}
        for uuid in candidate_uuids:
            try:
                data = await client.read_gatt_char(uuid)
            except Exception:
                continue
            if uuid.endswith("2a19-0000-1000-8000-00805f9b34fb") and data:
                metrics["battery_capacity"] = int(data[0])

        return metrics or None

    async def _read_jbd_metrics(self, client: BleakClient) -> dict[str, Any] | None:
        candidate_chars = [
            "0000ffe1-0000-1000-8000-00805f9b34fb",
            "0000fff1-0000-1000-8000-00805f9b34fb",
            "0000ff01-0000-1000-8000-00805f9b34fb",
        ]
        request_frame = bytes([0xDD, 0xA5, 0x03, 0x00, 0xFF, 0xFD, 0x77])

        for char_uuid in candidate_chars:
            notification_queue: asyncio.Queue[bytes] = asyncio.Queue()

            def _callback(_: Any, data: bytearray) -> None:
                notification_queue.put_nowait(bytes(data))

            try:
                await client.start_notify(char_uuid, _callback)
            except Exception:
                continue

            try:
                wrote = False
                for response_flag in (False, True):
                    try:
                        await client.write_gatt_char(char_uuid, request_frame, response=response_flag)
                        wrote = True
                        break
                    except Exception:
                        continue
                if not wrote:
                    await client.stop_notify(char_uuid)
                    continue

                frame = await self._collect_frame(notification_queue)
                await client.stop_notify(char_uuid)
                if frame:
                    decoded = self._decode_jbd_basic_info(frame)
                    if decoded:
                        return decoded
            except Exception:
                try:
                    await client.stop_notify(char_uuid)
                except Exception:
                    pass
                continue

        return None

    async def _collect_frame(self, queue: asyncio.Queue[bytes]) -> bytes | None:
        chunks: list[bytes] = []
        deadline = asyncio.get_running_loop().time() + 2.5
        while asyncio.get_running_loop().time() < deadline:
            timeout = max(deadline - asyncio.get_running_loop().time(), 0.05)
            try:
                chunk = await asyncio.wait_for(queue.get(), timeout=timeout)
            except TimeoutError:
                break
            chunks.append(chunk)
            merged = b"".join(chunks)
            if merged.startswith(b"\xDD") and merged.endswith(b"\x77") and len(merged) >= 8:
                return merged
        return None

    def _decode_jbd_basic_info(self, frame: bytes) -> dict[str, Any] | None:
        if len(frame) < 8:
            return None
        if frame[0] != 0xDD or frame[-1] != 0x77:
            return None
        command = frame[1]
        status = frame[2]
        length = frame[3]
        if command != 0x03 or status != 0x00:
            return None
        if len(frame) < 4 + length + 3:
            return None

        data = frame[4 : 4 + length]
        if len(data) < 20:
            return None

        voltage = int.from_bytes(data[0:2], byteorder="big", signed=False) / 100.0
        current = int.from_bytes(data[2:4], byteorder="big", signed=True) / 100.0
        soc_percent = int(data[19])
        metrics: dict[str, Any] = {
            "battery_voltage": round(voltage, 2),
            "battery_capacity": max(0, min(100, soc_percent)),
            "battery_charging_current": round(max(current, 0.0), 2),
            "battery_discharge_current": round(abs(min(current, 0.0)), 2),
            "bluetooth_protocol": "jbd_basic_info",
        }
        metrics.update(self._decode_jbd_temperatures(data))
        return metrics

    def _decode_jbd_temperatures(self, data: bytes) -> dict[str, Any]:
        """Decode optional JBD NTC values from basic-info data.

        The JBD basic-info frame stores NTC count at byte 22, followed by
        2-byte temperatures in deci-Kelvin. Convert them to Celsius.
        """
        if len(data) < 23:
            return {}
        sensor_count = int(data[22])
        if sensor_count <= 0:
            return {"battery_temperature_sensor_count": 0}

        temperatures: list[float] = []
        offset = 23
        for index in range(sensor_count):
            start = offset + index * 2
            end = start + 2
            if end > len(data):
                break
            raw = int.from_bytes(data[start:end], byteorder="big", signed=False)
            if raw <= 0:
                continue
            celsius = raw / 10.0 - 273.15
            if -40.0 <= celsius <= 125.0:
                temperatures.append(round(celsius, 1))

        if not temperatures:
            return {"battery_temperature_sensor_count": sensor_count}
        return {
            "battery_temperature": round(sum(temperatures) / len(temperatures), 1),
            "battery_temperature_min": min(temperatures),
            "battery_temperature_max": max(temperatures),
            "battery_temperature_sensor_count": sensor_count,
            "battery_temperature_sensors": temperatures,
        }
