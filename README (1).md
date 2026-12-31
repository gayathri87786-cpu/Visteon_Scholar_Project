# Car Instrument Cluster with Bluetooth Low Energy Navigation

A low-cost digital instrument-cluster prototype built for the Visteon Scholar Project. It combines an Android phone, an ESP32 development board, a Raspberry Pi 4B and a 5-inch HDMI touchscreen.

The dashboard displays simulated/bench-tested fuel, battery and speed values alongside turn-by-turn navigation information obtained from Google Maps on the phone.

> **Prototype notice:** This is an educational bench prototype, not a road-certified vehicle instrument. The seatbelt and door checks are simulated in software, and the potentiometers are test inputs rather than production vehicle sensors. Do not rely on the displayed values for real driving or vehicle safety.

## Features

- 800 × 480 dashboard designed for a 5-inch display.
- Fuel and battery gauges with percentage/voltage readouts and low-level warnings.
- Speed readout and bar, scaled from 0 to 120 km/h.
- Android app reads the ongoing Google Maps navigation notification and extracts trip time, remaining distance, ETA, next-turn distance and instruction.
- Navigation details are sent from the phone to the ESP32 over Bluetooth Low Energy (BLE).
- ESP32 forwards navigation and sensor information to the Raspberry Pi over USB serial.
- Automatic serial-port searching/reconnection in the dashboard.
- Normal and Safe Drive modes. Safe Drive displays simulated seatbelt/door checks and applies a 40 km/h warning threshold.
- Demo mode lets the dashboard be previewed without the ESP32 connected.

## System overview

```text
Google Maps notification
          |
          v
Android CarCluster app
(notification listener + navigation parser)
          |
          | Bluetooth Low Energy (custom GATT)
          v
ESP32 development board
(BLE server + analogue inputs)
          |
          | USB serial, 115200 baud
          v
Raspberry Pi 4B
(Python + pygame dashboard)
          |
          | HDMI video / touchscreen input
          v
5-inch 800 × 480 display
```

The Android phone supplies navigation data. The ESP32 reads the analogue inputs and acts as the BLE-to-USB-serial bridge. The Raspberry Pi receives the serial messages and renders the dashboard.

## Hardware

| Component | Purpose |
|---|---|
| Raspberry Pi 4B | Runs the dashboard |
| 5-inch 800 × 480 HDMI touchscreen | Displays the instrument cluster |
| ESP32 development board | Reads analogue inputs and provides BLE |
| Fuel potentiometer | Bench simulation of fuel sender |
| Battery potentiometer | Bench simulation of battery input |
| Speed potentiometer | Bench simulation of vehicle speed |
| USB cable | ESP32-to-Pi serial connection |
| Micro-HDMI-to-HDMI connection | Pi display output |
| 5 V power supply | Powers the prototype |

### ESP32 analogue connections

| Input | ESP32 pin | Purpose |
|---|---:|---|
| Fuel potentiometer wiper | GPIO34 | Fuel percentage |
| Battery potentiometer wiper | GPIO35 | Simulated battery reading |
| Speed potentiometer wiper | GPIO32 | Speed, 0–120 km/h |

For the bench setup, connect each potentiometer's outer pins to 3.3 V and GND, and its middle (wiper) pin to the corresponding ESP32 GPIO. Use the correct board ground reference.

**Real-vehicle warning:** Do not connect a vehicle battery or fuel sender directly to an ESP32 GPIO. Automotive voltage protection, suitable signal conditioning, isolation where required, fusing and proper calibration are necessary before any real-vehicle integration. The project report describes a possible voltage-divider approach, but this README does not certify a circuit as vehicle-safe.

## Software

- Raspberry Pi OS and Python 3
- `pygame` for dashboard graphics
- `pyserial` for USB serial communication
- Arduino IDE and NimBLE-Arduino for ESP32 firmware
- Android Studio and Kotlin for the Android application

## Repository / project contents

The supplied project materials contain:

- `dashboard.py` — Raspberry Pi dashboard program.
- `Mobile_Application/CarCluster2/` — Android Studio project (the uploaded archive is named `Mobile_Application.zip`).
- ESP32 Arduino firmware — required on the ESP32; keep its BLE UUIDs and serial message format compatible with the app and dashboard.
- `Visteon_Project_Report_Updated.docx` — project report and design/test documentation.

The uploaded Android archive also contains generated IDE/build folders. These are not required to understand the source application.

## Raspberry Pi setup

Open a terminal on the Raspberry Pi and run:

```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv
```

Create and activate a virtual environment:

```bash
python3 -m venv ~/carcluster-venv
source ~/carcluster-venv/bin/activate
```

Install the Python dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install pygame pyserial
```

Copy `dashboard.py` to the Raspberry Pi. For example, if it is copied into the home directory:

```bash
cd ~
python3 dashboard.py --demo
```

The dashboard uses fullscreen mode by default. `--demo` generates sample values and does not require an ESP32. To use live ESP32 data:

```bash
python3 dashboard.py
```

The program searches for USB serial devices such as `/dev/ttyUSB0` and `/dev/ttyACM0`. You can also specify the port:

```bash
python3 dashboard.py --port /dev/ttyUSB0
```

If permission to open the serial port is denied, check the device name and user permissions. On Raspberry Pi OS, adding the desktop user to the `dialout` group may be appropriate:

```bash
sudo usermod -aG dialout "$USER"
```

Log out and back in (or reboot) for the group change to take effect.

### Dashboard controls

| Input | Action |
|---|---|
| Tap NORMAL | Open Normal dashboard |
| Tap SAFE DRIVE | Run the Safe Drive check, then open dashboard |
| `N` | Select Normal on the mode screen |
| `S` | Select Safe Drive on the mode screen |
| `M` | Return to the mode selection screen |
| `Q` or `Esc` | Quit |
| Tap mode chip in header | Return to mode selection |
| Tap `X` in top-right | Quit |

For a desktop/windowed preview:

```bash
python3 dashboard.py --demo --windowed
```

To start directly in a mode:

```bash
python3 dashboard.py --demo --mode normal
python3 dashboard.py --demo --mode safe
```

## Android application setup

1. Extract `Mobile_Application.zip`.
2. Open the `CarCluster2` folder in Android Studio.
3. Allow Android Studio to sync the Gradle project.
4. Build and install the app on an Android phone that supports BLE.
5. Enable Bluetooth on the phone.
6. Open the app and grant the requested Bluetooth permissions.
7. Tap **Allow notification access** and enable notification access for CarCluster in Android Settings.
8. Start Google Maps navigation. The app should log the notification text and the parsed message.
9. Tap **Connect to CarCluster** if it has not connected automatically.

The app's BLE code currently contains a fixed ESP32 Bluetooth MAC address:

```text
3C:8A:1F:80:61:D2
```

If the ESP32 being used has a different address, update `ESP_MAC` in `BleLink.kt` to match it. The app also contains a service-UUID scan fallback if that address is made empty in the source.

The Android project declares a minimum SDK of 26. Android 12 and later require the Bluetooth Scan and Connect permissions; older supported versions use the location permission declared by the project. Notification access must be enabled separately by the user.

## ESP32 setup and wiring

1. Open the ESP32 firmware in Arduino IDE.
2. Install/select the NimBLE-Arduino library version compatible with the firmware source.
3. Select the correct ESP32 board and serial upload port.
4. Upload the firmware.
5. Connect the ESP32 to the Raspberry Pi using USB.
6. Confirm that the firmware and dashboard use the same baud rate: **115200**.

The ESP32 firmware must expose the BLE service and characteristics below and send the expected serial messages.

### BLE UUIDs

| Item | UUID |
|---|---|
| Dashboard service | `c0de0001-5a1e-4b1d-9c3a-1f2e3d4c5b6a` |
| Fuel characteristic | `c0de0002-5a1e-4b1d-9c3a-1f2e3d4c5b6a` |
| Navigation characteristic | `c0de0003-5a1e-4b1d-9c3a-1f2e3d4c5b6a` |

The Android app writes navigation messages to the Navigation characteristic. The Fuel characteristic is part of the documented GATT profile for fuel read/notification.

## Communication formats

### Phone to ESP32 over BLE

Navigation message:

```text
M|remaining time|remaining distance|arrival time|next-turn distance|instruction
```

Example:

```text
M|46 min|5.3 km|12:05 pm|60 m|Turn left
```

A message of `M|` indicates that navigation has ended and the dashboard should clear the navigation panel.

### ESP32 to Raspberry Pi over USB serial

Sensor data is sent as a JSON line. The current dashboard accepts the extended format:

```json
{"fuel_adc":2048,"fuel_pct":50,"batt_adc":3072,"batt_voltage":12.08,"batt_pct":75,"speed_adc":2048,"speed_kmh":60}
```

Navigation data is forwarded with an `N,` prefix:

```text
N,M|46 min|5.3 km|12:05 pm|60 m|Turn left
```

The baud rate is **115200**. Each message should be sent as a newline-terminated line so the dashboard can read it with `readline()`.

## Driving modes

### Normal

- Opens the dashboard directly after mode selection.
- Shows fuel, battery, speed and navigation.
- Does not apply the Safe Drive 40 km/h warning.

### Safe Drive

- Shows a software-generated sequence for seatbelts, doors and the 40 km/h speed limit.
- Displays **ALL SECURE** after the checks.
- Shows the 40 km/h limit marker.
- Turns the speed value amber near the threshold and red when the limit is exceeded.
- Displays an **OVER SPEED LIMIT** warning when speed exceeds 40 km/h.

**Important:** The seatbelt and door states are not read from physical sensors. They are simulated screen checks only.

## Calibration and prototype assumptions

- The dashboard canvas is 800 × 480 and is scaled to the display.
- Fuel percentage is derived from the ESP32 ADC input.
- The battery voltage shown by the current dashboard is a simulated/calibrated value derived from the potentiometer input. It is not a measurement of a real vehicle battery.
- Speed is simulated using a potentiometer and mapped to 0–120 km/h.
- Low-fuel warning threshold: 15%.
- Low-battery warning threshold: 11.5 V.
- Safe Drive speed threshold: 40 km/h.
- Sensor data is considered stale after approximately 2 seconds; navigation data is cleared after approximately 20 seconds without an update.

Review the constants near the top of `dashboard.py` and the ESP32 firmware together when changing calibration or thresholds.

## Troubleshooting

| Problem | Checks |
|---|---|
| Dashboard does not open | Run it from the Raspberry Pi desktop session; check Python, `pygame` and display availability. |
| `No module named pygame` | Activate the virtual environment and install `pygame`. |
| `No module named serial` | Install `pyserial` in the same Python environment. |
| `NO SIGNAL` / serial searching | Check USB cable, ESP32 power, `/dev/ttyUSB0` or `/dev/ttyACM0`, baud rate and serial permissions. |
| Navigation says “Waiting for phone...” | Check Google Maps navigation, Android notification access, Bluetooth permissions and BLE connection. |
| App cannot connect to ESP32 | Check the ESP32 MAC address configured in `BleLink.kt`, BLE UUIDs, Bluetooth state and permissions. |
| Navigation text is missing or incorrect | Inspect the app's RAW log. Google Maps notification text can vary by app version and language; the parser may need adjustment. |
| Touch positions are inaccurate | Recheck the touchscreen calibration and display orientation on the Raspberry Pi. |

## Known limitations

- The analogue inputs are potentiometer-based simulations, not production vehicle sensors.
- Seatbelt and door checks are simulated; no physical sensors are connected.
- The battery voltage is simulated and must not be treated as an actual battery measurement.
- The navigation parser depends on Google Maps notification text, which may change between versions or languages.
- The project is a prototype and has not been established as suitable for use as a certified automotive instrument cluster.

## Future improvements

Possible next steps include integrating properly conditioned vehicle sensor signals, adding actual seatbelt/door inputs, improving navigation parsing across Google Maps versions, adding robust automotive power protection, and validating the complete system under realistic operating conditions.

## Team

- Gayathri S
- Lakshitaa B
- Tarun Sundar
- Sundarrajan

SASTRA Deemed University, Thanjavur.

---

## License

No license information was supplied with the project files. Add a license here if the team intends to publish or redistribute the source code.
