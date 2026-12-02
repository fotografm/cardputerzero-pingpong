# Heltec V3 partner firmware

`LoRa_PingPong/LoRa_PingPong.ino` is the Heltec WiFi LoRa 32 V3 end of the
ping pong link. It works on air with the CardputerZero app in this
repository.

## Origin and licence

This sketch is **not original work of this project**. It is a modified copy
of the example `examples/LoRa_rx_tx/LoRa_rx_tx.ino` from the Arduino library
**Heltec_ESP32_LoRa_v3** version 0.9.2 by **Rop Gonggrijp**
(<https://github.com/ropg/Heltec_ESP32_LoRa_v3>).

- The original is © 2024 Rop Gonggrijp, released under the **MIT License**.
  The original copyright notice and licence text are kept unchanged in
  [`LoRa_PingPong/LICENSE`](LoRa_PingPong/LICENSE), as the MIT License
  requires. Keep that file with the sketch if you copy or redistribute it.
- Our changes are listed in the header comment of the sketch. Only five
  settings and one comment changed; the program code itself is unchanged.
  The changes are released under the MIT License of this repository (see the
  root [`LICENSE`](../LICENSE)).

| Setting | Original | This copy |
|---|---|---|
| `PAUSE` | 300 | 60 (s) |
| `FREQUENCY` | 866.3 | 869.525 (MHz) |
| `BANDWIDTH` | 250.0 | 62.5 (kHz) |
| `SPREADING_FACTOR` | 9 | 8 |
| `TRANSMIT_POWER` | 0 | -9 (dBm) |

## Libraries it needs (not included here)

This repository contains none of the libraries below. Install them
yourself, for example with the Arduino Library Manager or arduino-cli. Each
one comes with its own licence.

| Library | Version tested | Author | Licence |
|---|---|---|---|
| [Heltec_ESP32_LoRa_v3](https://github.com/ropg/Heltec_ESP32_LoRa_v3) | 0.9.2 | Rop Gonggrijp | MIT |
| [RadioLib](https://github.com/jgromes/RadioLib) | **6.6.0** (7.x does not compile with the library above) | Jan Gromeš | MIT |
| [HotButton](https://github.com/ropg/HotButton) | 0.1.1 | Rop Gonggrijp | MIT |
| [ESP8266 and ESP32 OLED driver for SSD1306 displays](https://github.com/ThingPulse/esp8266-oled-ssd1306) | 4.6.2 | ThingPulse, Daniel Eichhorn, Fabrice Weinberg | MIT |
| [arduino-esp32](https://github.com/espressif/arduino-esp32) board package | 3.0.7 | Espressif Systems | LGPL-2.1 |

The build also needs Python's `pyserial` (Debian/Ubuntu package
`python3-serial`) for the ESP32 tools.

## Build and upload

```
A=arduino-cli
B=esp32:esp32:heltec_wifi_lora_32_V3
$A config add board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
$A core update-index
$A core install esp32:esp32@3.0.7
$A lib install Heltec_ESP32_LoRa_v3@0.9.2
$A lib install RadioLib@6.6.0
cd heltec/LoRa_PingPong
$A compile -b $B .
$A upload  -b $B -p /dev/ttyUSB0 .
```

Plug in only the Heltec so that it is `/dev/ttyUSB0` (CP210x). Serial
output is at 115200 baud: `$A monitor -p /dev/ttyUSB0 -c baudrate=115200`.

Settings are the defines at the top of the sketch. Changing them needs a new
upload, and the packet counter restarts at 0. The CardputerZero app must use
the same frequency, bandwidth and spreading factor. TX power can differ.
Before raising `TRANSMIT_POWER`, read section 8 of the main
[README](../README.md#8-measuring-tips-and-heltec-v3-quirks): with this
sketch the Heltec's output stops rising at about 14 dBm, and at close range
high power overloads both receivers.
