import asyncio
import datetime
import time
from pathlib import Path
from typing import Tuple

from bleak import BleakClient
from bleak.exc import BleakError


ADDRESS = "084A79F6-611A-22DE-1A63-1BB6784D9D1B" # <- replace with your device's address
SERVICE_UUID = "1a3fd0e7-b1f3-ac9e-2e49-b647b2c4f8da"
CHARACTERISTIC_UUID = "01000000-1111-1111-1111-111111111111"

OUTPUT_DIR = Path("captures")
QUEUE_MAXSIZE = 2048  # prevent unbounded memory use if writer lags

_STOP_MARKER: Tuple[int, bytes] | None = None


async def packet_writer(queue: asyncio.Queue, bin_path: Path, log_path: Path) -> None:
    """Persist queued BLE packets (timestamp_ns, payload) to disk."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if bin_path.exists() or log_path.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing capture files: {bin_path}, {log_path}"
        )

    offset = 0
    with bin_path.open("wb") as bin_file, log_path.open("w", encoding="utf-8") as log_file:
        log_file.write("timestamp_iso,timestamp_ns,offset,length\n")

        while True:
            item = await queue.get()
            if item is _STOP_MARKER:
                queue.task_done()
                break

            timestamp_ns, payload = item
            queue.task_done()

            length = len(payload)
            timestamp_sec = timestamp_ns / 1_000_000_000
            timestamp_iso = datetime.datetime.fromtimestamp(
                timestamp_sec, datetime.timezone.utc
            ).isoformat()

            bin_file.write(payload)
            bin_file.flush()

            log_file.write(f"{timestamp_iso},{timestamp_ns},{offset},{length}\n")
            log_file.flush()

            offset += length


async def capture_audio_notifications() -> None:
    """Subscribe to the audio characteristic and record every notification."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    session_tag = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    bin_path = OUTPUT_DIR / f"audio_{session_tag}.bin"
    log_path = OUTPUT_DIR / f"audio_{session_tag}.csv"

    queue: asyncio.Queue[Tuple[int, bytes]] = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
    dropped_packets = 0

    writer_task = asyncio.create_task(packet_writer(queue, bin_path, log_path))

    try:
        async with BleakClient(ADDRESS) as client:
            print(f"✅ Connected to {ADDRESS}")

            mtu = getattr(client, "mtu_size", None)
            if mtu is not None:
                print(f"📦 Negotiated MTU: {mtu} bytes")
            else:
                print("📦 MTU size not reported by current backend.")

            services = client.services
            service = services.get_service(SERVICE_UUID)
            if service is None:
                raise RuntimeError(f"Service {SERVICE_UUID} not found on device.")

            characteristic = service.get_characteristic(CHARACTERISTIC_UUID)
            if characteristic is None:
                raise RuntimeError(
                    f"Characteristic {CHARACTERISTIC_UUID} not found in service."
                )

            print(
                f"📡 Subscribing to {CHARACTERISTIC_UUID} "
                f"(properties: {characteristic.properties})"
            )

            def handle_notification(_: int, data: bytearray) -> None:
                nonlocal dropped_packets
                packet = (time.time_ns(), bytes(data))
                try:
                    queue.put_nowait(packet)
                except asyncio.QueueFull:
                    dropped_packets += 1

            await client.start_notify(CHARACTERISTIC_UUID, handle_notification)
            print("🎙️ Listening for audio packets. Press Ctrl+C to stop recording.")

            try:
                while True:
                    await asyncio.sleep(1.0)
            finally:
                await client.stop_notify(CHARACTERISTIC_UUID)

    except (BleakError, RuntimeError) as exc:
        print(f"⚠️ Capture aborted: {exc}")
    except asyncio.CancelledError:
        raise
    finally:
        await queue.put(_STOP_MARKER)
        await writer_task
        if dropped_packets:
            print(f"⚠️ Dropped {dropped_packets} notifications due to a full queue.")
        print(f"💾 Capture saved to {bin_path} and {log_path}")


def main() -> None:
    try:
        asyncio.run(capture_audio_notifications())
    except KeyboardInterrupt:
        print("\n🛑 Recording stopped by user.")


if __name__ == "__main__":
    main()
