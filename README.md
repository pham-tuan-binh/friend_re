# Friend Pendant BLE Protocol

This document describes how to connect to the **Friend** pendant over Bluetooth Low Energy (BLE) and interpret its services and characteristics.

It is based on reverse-engineering work carried out using a BLE scanner and custom Python scripts.

---

## 🧭 Overview

The Friend pendant communicates using **Bluetooth Low Energy (BLE)**.  
It exposes two main services:

1. **Custom Service** — used for audio streaming, button state, and control.
2. **SMP Service** — standard Nordic Semiconductor (nRF) service for firmware management.

## 📡 BLE Services and Characteristics

### **1. Custom Service**

**UUID:** `1a3fd0e7-b1f3-ac9e-2e49-b647b2c4f8da`

This is the primary service handling **audio streaming**, **button inputs**, and **device control**.

| Characteristic UUID                    | Properties             | Purpose / Notes                                                                                             |
| -------------------------------------- | ---------------------- | ----------------------------------------------------------------------------------------------------------- |
| `01000000-1111-1111-1111-111111111111` | Notify                 | **Audio stream** — continuously updates (≈30 ms interval, 95 bytes each). LC3-encoded mono audio at 16 kHz. |
| `02000000-1111-1111-1111-111111111111` | Notify                 | Possibly metadata or secondary stream (unverified).                                                         |
| `03000000-1111-1111-1111-111111111111` | Notify                 | **Button state** — toggles last byte (0→1) when tapped.                                                     |
| `05000000-1111-1111-1111-111111111111` | Notify                 | Unknown — does not update frequently.                                                                       |
| `06000000-1111-1111-1111-111111111111` | Notify                 | Unknown.                                                                                                    |
| `08000000-1111-1111-1111-111111111111` | Notify                 | Unknown.                                                                                                    |
| `04000000-1111-1111-1111-111111111111` | Write Without Response | Likely control or configuration command channel.                                                            |
| `99000000-1111-1111-1111-111111111111` | Write Without Response | Unknown purpose.                                                                                            |
| `07000000-1111-1111-1111-111111111111` | Write Without Response | Unknown purpose.                                                                                            |

Each **Notify** characteristic has a descriptor:

```
00002902-0000-1000-8000-00805f9b34fb
```

This is a standard **Client Characteristic Configuration Descriptor (CCCD)** used to enable notifications.

---

### **2. SMP Service**

**UUID:** `8d53dc1d-1db7-4cd3-868b-8a527460aa84`

A standard **Simple Management Protocol (SMP)** service used for **firmware management and updates** on Nordic (nRF) devices.

| Characteristic UUID                    | Properties                     | Purpose                                        |
| -------------------------------------- | ------------------------------ | ---------------------------------------------- |
| `da2e7828-fbce-4e01-ae9e-261174997c48` | Notify, Write Without Response | SMP transport for firmware update and control. |

---

## 🎧 Audio Streaming Details

- **Characteristic:** `01000000-1111-1111-1111-111111111111`
- **Direction:** Notify → Central
- **Update Rate:** ~30 ms per packet
- **Packet Size:** 95 bytes
- **Header Size:** 5 bytes
- **Codec:** LC3 (Low Complexity Communication Codec)
- **Audio Format:** 16 kHz, mono, 10 ms frames × 3 per packet
- **Approx. Bitrate:** ~25 kbit/s (calculated)

Each packet ends with a **2-byte counter** that increments with every notification, useful for reconstructing the stream in order. 3 zero bytes also serves as padding between the audio data and the counter.

---

## 🛠 Capture & Analysis Helpers

The repository includes helper scripts for recording the pendant's audio stream and a companion notebook for analyzing captures.

### Prerequisites

- Python 3.12+
- UV package manager

Update the `ADDRESS` constant near the top of each script to match your pendant before running the commands below.

To install prerequesites:

```bash
uv sync
```

### Record Raw LC3 Packets (`audio_to_bin.py`)

```bash
uv run audio_to_bin.py
```

- Run `python audio_to_bin.py` to subscribe to the audio characteristic and persist every notification payload.
- The script writes two files under `captures/` using a timestamped tag:
  - `audio_<timestamp>.bin`: concatenated LC3 payload bytes (no footer/counter stripping).
  - `audio_<timestamp>.csv`: per-packet metadata (`timestamp`, `offset`, `length`).
- Use `Ctrl+C` to stop capturing. The script flushes remaining packets and reports any queue overruns.

### Record WAV Audio (`audio_to_binwav.py`)

```bash
uv run audio_to_wav.py
```

- Requires the `lc3` Python package (installed via the project dependencies).
- Run `python audio_to_wav.py` to capture and decode notifications to 16 kHz mono PCM on the fly.
- Outputs in `captures/`:
  - `audio_<timestamp>.wav`: decoded audio stream.
  - `audio_<timestamp>_lc3.bin`: raw LC3 frames (footer removed) for later inspection.
- The script guards against overwriting existing files and reports dropped packets or truncated frames.

### Analyze Captures (`audio_pattern_analysis.ipynb`)

- Launch Jupyter: `jupyter lab audio_pattern_analysis.ipynb` (or `jupyter notebook ...`).
- Set `capture_tag` in the first code cell to the timestamp shared by the `.csv`/`.bin` files you want to inspect.
- The notebook uses the metadata CSV to study packet cadence, payload sizes, and LC3 frame structure; run cells sequentially to generate plots and statistics.
