"""
Subscribe to the BLE audio characteristic and persist decoded LPC3 audio as WAV.

This script mirrors the connection flow in `capture_audio.py` but decodes each
notification payload with `lc3py` so that the captured stream is immediately
available as 16 kHz mono PCM audio.
"""

from __future__ import annotations

import asyncio
import datetime
import time
import wave
from pathlib import Path
from typing import Tuple

import numpy as np
from bleak import BleakClient
from bleak.exc import BleakError

try:
    import lc3
except ImportError as exc:  # pragma: no cover - early exit guard
    raise SystemExit(
        "The `lc3` package is required. Install with `pip install lc3` (lc3py)."
    ) from exc


ADDRESS = "084A79F6-611A-22DE-1A63-1BB6784D9D1B" # <- replace with your device's address
SERVICE_UUID = "1a3fd0e7-b1f3-ac9e-2e49-b647b2c4f8da"
CHARACTERISTIC_UUID = "01000000-1111-1111-1111-111111111111"

OUTPUT_DIR = Path("captures")
QUEUE_MAXSIZE = 2048

# Packet and codec layout (see `audio_pattern_analysis.ipynb`)
EXPECTED_PACKET_LEN = 95
PACKET_FOOTER_LEN = 5
LC3_FRAME_BYTES = 30
FRAME_DURATION_US = 10_000
SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2  # bytes (int16)

_STOP_MARKER: Tuple[int, bytes] | None = None


def _pcm_to_bytes(pcm: np.ndarray) -> bytes:
    """Convert lc3pcm output to little-endian int16 bytes."""
    arr = np.asarray(pcm)
    if arr.dtype != np.int16:
        arr = np.clip(arr, -1.0, 1.0)
        arr = (arr * np.iinfo(np.int16).max).astype(np.int16)
    return arr.tobytes()


async def wav_writer(queue: asyncio.Queue, wav_path: Path, lc3_path: Path) -> None:
    """Decode queued BLE packets to PCM and stream them into a WAV file."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if wav_path.exists() or lc3_path.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing output files: {wav_path}, {lc3_path}"
        )

    frame_buffer = bytearray()
    decoder = lc3.Decoder(FRAME_DURATION_US, SAMPLE_RATE)
    lc3_frames_written = 0
    pcm_samples_written = 0

    with wave.open(str(wav_path), "wb") as wav_file, lc3_path.open("wb") as lc3_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(SAMPLE_RATE)

        while True:
            item = await queue.get()
            if item is _STOP_MARKER:
                queue.task_done()
                break

            _timestamp_ns, payload = item
            queue.task_done()

            if len(payload) < PACKET_FOOTER_LEN:
                continue

            if len(payload) != EXPECTED_PACKET_LEN:
                # Keep partial packets for forensics but attempt to decode what we can.
                print(
                    f"Unexpected packet length {len(payload)} "
                    f"(expected {EXPECTED_PACKET_LEN}); attempting to decode payload."
                )

            frame_buffer.extend(payload[:-PACKET_FOOTER_LEN])
            lc3_file.write(payload[:-PACKET_FOOTER_LEN])

            while len(frame_buffer) >= LC3_FRAME_BYTES:
                frame = bytes(frame_buffer[:LC3_FRAME_BYTES])
                del frame_buffer[:LC3_FRAME_BYTES]

                pcm = decoder.decode(frame)
                wav_file.writeframes(_pcm_to_bytes(pcm))

                lc3_frames_written += 1
                pcm_samples_written += len(pcm)

    if frame_buffer:
        print(
            f"Dropped {len(frame_buffer)} trailing LC3 bytes (incomplete frame) at EOF."
        )

    duration = pcm_samples_written / SAMPLE_RATE if SAMPLE_RATE else 0
    print(
        f"Wrote {lc3_frames_written} LC3 frames "
        f"({duration:.2f}s @ {SAMPLE_RATE} Hz) to {wav_path}"
    )
    print(f"Raw LC3 stream saved to {lc3_path}")


async def save_audio_notifications() -> None:
    """Subscribe to the audio characteristic and decode to WAV in real time."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    session_tag = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    wav_path = OUTPUT_DIR / f"audio_{session_tag}.wav"
    lc3_path = OUTPUT_DIR / f"audio_{session_tag}_lc3.bin"

    queue: asyncio.Queue[Tuple[int, bytes]] = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
    dropped_packets = 0

    writer_task = asyncio.create_task(wav_writer(queue, wav_path, lc3_path))

    try:
        async with BleakClient(ADDRESS) as client:
            print(f"Connected to {ADDRESS}")

            mtu = getattr(client, "mtu_size", None)
            if mtu is not None:
                print(f"Negotiated MTU: {mtu} bytes")
            else:
                print("MTU size not reported by current backend.")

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
                f"Subscribing to {CHARACTERISTIC_UUID} "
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
        print(f"Capture aborted: {exc}")
    except asyncio.CancelledError:
        raise
    finally:
        await queue.put(_STOP_MARKER)
        await writer_task
        if dropped_packets:
            print(f"Dropped {dropped_packets} notifications due to a full queue.")


def main() -> None:
    try:
        asyncio.run(save_audio_notifications())
    except KeyboardInterrupt:
        print("\nRecording stopped by user.")


if __name__ == "__main__":
    main()
