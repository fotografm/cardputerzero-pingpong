# cardputerzero-pingpong

LoRa ping pong for the **M5Stack CardputerZero** with the **Cap LoRa-1262**
(SX1262). It works on air with a **Heltec WiFi LoRa 32 V3** running the
`LoRa_rx_tx` example from the
[heltec_esp32_lora_v3](https://github.com/ropg/heltec_esp32_lora_v3) Arduino
library, so a Cardputer and a Heltec can test antennas and radio paths against
each other.

Each side sends a numbered packet every *PAUSE* seconds (or when you press a
key) and shows the RSSI and SNR of every packet it receives. The Cardputer
also writes every transmit and receive event to a CSV file.

![PingPong on the CardputerZero](docs/screen.png)

---

## Contents

1. [What you need](#1-what-you-need)
2. [Install on the CardputerZero](#2-install-on-the-cardputerzero)
3. [Set up the Heltec V3 partner](#3-set-up-the-heltec-v3-partner)
4. [Using the app](#4-using-the-app)
5. [The CSV log](#5-the-csv-log)
6. [Radio settings and on-air compatibility](#6-radio-settings-and-on-air-compatibility)
7. [How it works](#7-how-it-works)
8. [Measuring tips and Heltec V3 quirks](#8-measuring-tips-and-heltec-v3-quirks)
9. [Troubleshooting](#9-troubleshooting)
10. [Uninstall](#10-uninstall)

---

## 1. What you need

- M5Stack CardputerZero running the stock M5 image (Debian 13 "trixie", M5
  launcher), with the **Cap LoRa-1262** fitted and an 868 MHz antenna on it.
  **Never transmit without an antenna.**
- Network access to the Cardputer (Wi-Fi or Ethernet) and SSH as the default
  user, who must be in the groups `spi gpio i2c input video`. The stock image
  already sets this up.
- A partner: a Heltec WiFi LoRa 32 V3 with the sketch from section 3, or a
  second Cardputer with this app.

The app only uses Python modules that come with the stock image (`spidev`,
`gpiod` 2.x, `smbus`, `PIL`, `numpy`, `evdev`), so nothing is installed with
apt or pip.

## 2. Install on the CardputerZero

Copy the repository to the Cardputer as a tarball and run the installer:

```
# on your PC, in the folder that contains the repo
tar czf pp.tgz cardputerzero-pingpong
scp pp.tgz user@<cardputer-ip>:

# on the Cardputer
mkdir -p ~/pp-src && tar xzf pp.tgz -C ~/pp-src --strip-components=1
cd ~/pp-src && ./install.sh
```

`install.sh` puts these files in place:

| File | Purpose |
|---|---|
| `~/cardputerzero-pingpong/pingpong.py` | the app |
| `/usr/local/bin/cz-pingpong` | launcher wrapper (stderr goes to `/tmp/cz-pingpong.err`) |
| `/usr/share/APPLaunch/applications/cz-pingpong.desktop` | entry "PingPong" in the M5 launcher |
| `/usr/share/APPLaunch/share/images/cz-pingpong.png` | icon |

The M5 launcher (`APPLaunch`, a systemd user service) is restarted only if
the launcher entry or icon is new or changed, because a launcher restart
closes whatever app is open. When only `pingpong.py` changes, quit and
reopen PingPong to load the new version.

**Updating:** unpack a new tarball over `~/pp-src` and run `./install.sh`
again. Settings and logs are kept.

## 3. Set up the Heltec V3 partner

Tested with arduino-cli 1.2.2 on Linux; the Arduino IDE 2.x works the same way.

| Component | Version |
|---|---|
| Board package | `esp32:esp32` **3.0.7** (index URL `https://espressif.github.io/arduino-esp32/package_esp32_index.json`) |
| Board | `esp32:esp32:heltec_wifi_lora_32_V3` |
| Library | `Heltec_ESP32_LoRa_v3` **0.9.2** |
| RadioLib | **6.6.0**. RadioLib 7.x fails with `no matching function for call to 'SX1262::begin()'`. |
| Python module | `pyserial` (Debian/Ubuntu package `python3-serial`). The build needs it; without it you get `ModuleNotFoundError: No module named 'serial'`. |

```
A=arduino-cli
$A config add board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
$A core update-index
$A core install esp32:esp32@3.0.7
$A lib install Heltec_ESP32_LoRa_v3
$A lib install RadioLib@6.6.0
```

The ready-made sketch is in [`heltec/LoRa_PingPong/`](heltec/LoRa_PingPong/).
See [`heltec/README.md`](heltec/README.md) for its origin, licence and build
steps. It is the library's `examples/LoRa_rx_tx/LoRa_rx_tx.ino` with these
defines changed:

```
#define PAUSE               60
#define FREQUENCY           869.525
#define BANDWIDTH           62.5
#define SPREADING_FACTOR    8
#define TRANSMIT_POWER      -9      // see section 8 before raising this
```

Compile and upload, with only the Heltec plugged in:

```
B=esp32:esp32:heltec_wifi_lora_32_V3
cd heltec/LoRa_PingPong
$A compile -b $B .
$A upload  -b $B -p /dev/ttyUSB0 .
```

The Heltec shows `TX [n] OK (119 ms)` for each packet it sends. For each
packet it receives it shows `RX [n]` with RSSI and SNR, on the OLED and on
the serial port (115200 baud). Short press on PRG sends a packet now; a long
press switches the board off. Changing the TX power needs a new upload, and
the counter restarts at 0.

## 4. Using the app

Open **PingPong** from the M5 launcher. The app powers up the LoRa cap, sets
up the radio and starts receiving. The first automatic packet goes out
*PAUSE* seconds later; press Space to send one straight away.

### Screen

| Line | Content |
|---|---|
| Title bar | host name (green), "PingPong" and the clock |
| Settings | frequency, bandwidth, SF, coding rate, sync word (yellow) |
| TX line | TX power, interval and countdown to the next packet (yellow) |
| Counters | packets sent, received, and received with errors |
| *(blank line)* | |
| Event list | up to 6 lines, oldest at the top and newest at the bottom. TX in yellow, RX in cyan, errors in red. The newest good RX reading is drawn in larger type. |
| Key help | |

### Keys

| Key | Action |
|---|---|
| Space or Enter | send a packet now |
| F / X (Fn+F / Fn+X = Up / Down) | TX power +1 / −1 dBm, range −9 … +22 |
| D / A | pause longer / shorter: 0, 5, 10, 15, 30, 60, 120, 300, 600 s. 0 = send only on a key press. |
| C | clear the event list |
| Esc or `` ` `` | quit |

TX power and pause are stored in
`~/.config/cardputerzero-pingpong/config.json` (defaults +14 dBm and 60 s), for
example `{"power": -9, "pause": 60}`. To set them without the keyboard, edit
this file while the app is closed.

### Duty cycle

869.4–869.65 MHz is the EU sub-band with a **10 % duty cycle** and up to
500 mW ERP. After every transmission the app waits until at least
airtime ÷ 10 % has passed before the next one. With ~112 ms per packet that
is about 1.1 s, so the limit only matters if you press Space quickly. Then
the screen shows "Duty cycle 10%: wait n s".

The Heltec sketch applies its own, stricter 1 % rule (`minimum_pause = tx_time * 100`).
With a 60 s pause neither limit is ever reached.

### The radio is released on quit

Like every LoRa app on the Cardputer, PingPong takes the radio when it
starts and releases it when it exits. On quit it puts the SX1262 to sleep,
releases the GPIO lines and the SPI device, and switches the cap's 5 V off
again if it was off at start. If another process still holds the radio's
SPI device, PingPong names that process and exits on any key.

## 5. The CSV log

One file per day: `~/pingpong-logs/pingpong-YYYYMMDD.csv`, flushed after
every row.

| Column | Content |
|---|---|
| `utc`, `local` | timestamp |
| `event` | `TX`, `TX_FAIL`, `RX`, `RX_CRC` (CRC error), `RX_HDR` (header error) |
| `counter`, `payload` | the packet number. For RX this is the partner's counter. |
| `rssi_dbm`, `snr_db` | RX events only |
| `tx_power_dbm`, `airtime_ms` | TX events only |
| `freq_mhz`, `bw_khz`, `sf`, `cr` | radio settings |

Example:

```
utc,local,event,counter,payload,rssi_dbm,snr_db,tx_power_dbm,airtime_ms,freq_mhz,bw_khz,sf,cr
2026-12-02T16:53:58Z,2026-12-02 17:53:58,RX,6,6,-24.0,10.5,,,869.525,62.5,8,4/7
2026-12-02T16:54:21Z,2026-12-02 17:54:21,TX,4,4,,,14,111.6,869.525,62.5,8,4/7
```

Gaps in the partner's counter in the `RX` rows are lost packets.

To get the files onto a PC:

- Run `scp user@<cardputer-ip>:pingpong-logs/*.csv .`
- Or open `sftp://user@<cardputer-ip>/home/user/pingpong-logs/` in a file
  manager (Nemo, Nautilus, Dolphin).

## 6. Radio settings and on-air compatibility

The Heltec sketch sets only frequency, bandwidth, SF and power. Everything
else comes from **RadioLib's defaults**, and the Cardputer has to match them
exactly:

| Setting | Value | Note |
|---|---|---|
| Frequency | 869.525 MHz | EU 869.4–869.65 MHz: 10 % duty cycle, 500 mW ERP |
| Bandwidth | 62.5 kHz | |
| Spreading factor | 8 | |
| Coding rate | **4/7** | RadioLib default. Reticulum and Meshtastic usually use 4/5 or 4/8, which won't decode. |
| Sync word | **0x12** | RadioLib "private" sync word = SX126x registers 0x0740/0x0741 = `0x14 0x24` |
| Preamble | 8 symbols | |
| Header / CRC | explicit / on | |
| IQ | normal | |
| Low data rate optimisation | off | symbol time 4.1 ms < 16 ms |
| Payload | the counter as ASCII digits | `"0"`, `"1"`, `"2"`… with no terminator |

The time on air for a 2-byte payload is about 112 ms. Both boards measure
119 ms from TX start to TxDone.

Frequency, bandwidth, SF, coding rate and sync word are constants at the top
of `pingpong.py`. If you change them, change the Heltec sketch to match.

## 7. How it works

### Hardware (Cap LoRa-1262 on the CardputerZero)

| Signal | Connection |
|---|---|
| SPI | SPI0, chip select CE1 (GPIO7) → `/dev/spidev0.1`. The kernel drives CS. The LCD is on CE0. |
| RESET | GPIO26 |
| BUSY | GPIO22 |
| DIO1 (IRQ) | GPIO23 |
| TCXO | powered from SX1262 DIO3 at 1.8 V |
| RF switch | driven by SX1262 DIO2 |
| Cap 5 V | `/sys/class/leds/ext_5v_out/brightness` (0/1). Group `gpio` may write it. |
| Antenna switch enable | PI4IOE5V6408 I/O expander on I²C1 address 0x43, pin P0 high |

### Driver

`pingpong.py` has its own small SX1262 driver built on `spidev` and
`libgpiod` 2.x, with no LoRa library. Startup sequence:

1. Power the cap if needed and set the I/O expander's P0 high.
2. Pulse RESET, wait for BUSY low, then `SetStandby(RC)`.
3. `SetDIO3AsTCXOCtrl(1.8 V)`, `Calibrate(all)`, `ClearDeviceErrors`.
4. `SetPacketType(LoRa)`, `SetRegulatorMode(DC-DC)`, `SetDIO2AsRfSwitchCtrl`,
   `CalibrateImage(863–870 MHz)`.
5. `SetRfFrequency`, `SetPaConfig` for the SX1262 high-power PA, the
   PA-clamping errata fix, over-current protection at 140 mA, and
   `SetTxParams(power, 200 µs ramp)`.
6. `SetModulationParams(SF8, 62.5 kHz, 4/7, LDRO off)` and
   `SetPacketParams(8, explicit, len, CRC on, IQ normal)`.
7. Sync word registers, the IQ errata fix, and RX boosted gain (register 0x08AC = 0x96).
8. Route TxDone, RxDone, header error, CRC error and timeout to DIO1, then
   check `GetDeviceErrors`.

At run time the radio sits in continuous RX. The main loop polls the DIO1
line every 20 ms, which costs almost no CPU. When it is high, the loop reads the IRQ
flags, `GetPacketStatus` (RSSI = −RssiPkt/2, SNR = SnrPkt/4) and the
payload. To transmit it goes to standby, writes the buffer, calls `SetTx`,
waits for TxDone, and returns to RX. On quit it calls `SetStandby` and
`SetSleep(cold start)`.

### Screen and keyboard

The screen is drawn with PIL, converted to RGB565 with numpy, and written to
the LCD framebuffer (`/dev/fb_lcd`, falling back to `/dev/fb0`; 320×170). It is redrawn
on every event and once a second for the countdown. The built-in keyboard is
read with `evdev` and grabbed while the app runs, so the launcher ignores
the key presses. Everything runs in one asyncio loop with no threads.

### Rendering a test image

```
python3 ~/cardputerzero-pingpong/pingpong.py --snapshot /tmp/pp.png
```

This renders a sample screen to a PNG without touching the radio, keyboard
or LCD.

## 8. Measuring tips and Heltec V3 quirks

### Heltec V3 output power stops rising at about 14 dBm with this sketch

Measured with a TinySA Ultra (max hold, 40 dB external attenuator), Heltec V3
running this `LoRa_rx_tx` sketch:

| `TRANSMIT_POWER` set | Measured output |
|---|---|
| 0 dBm | −0.4 dBm |
| 10 dBm | 9.6 dBm |
| 16 dBm | 14.0 dBm |
| 20 dBm | 13.6 dBm |
| 22 dBm | 13.6 dBm |

Up to about 10 dBm the setting is accurate. Above about 16 dBm the output
**stops rising and even drops slightly**, so settings above 16 only cost
current. The same Heltec board reached about 20 dBm at a setting of 22 under
Meshtastic and Reticulum, so the hardware can do more. The limit comes from
this sketch and library combination. Remember this when you compare the two ends:
"14 dBm" on the Heltec and 14 dBm on the Cardputer are not necessarily the
same real power. The Cardputer's cap has not been measured yet.

### Don't measure at close range with high power: the receivers overload

The SX1262's RSSI reading is reliable roughly between its sensitivity limit
and about −40 dBm. Closer and louder than that, the receiver front end
saturates and the readings stop meaning much. On a desk, both boards with
identical antennas:

| TX power (both) | Heltec shows | Cardputer shows | Difference |
|---|---|---|---|
| +14 dBm | −19 dBm | −27 dBm | 8 dB |
| −9 dBm | −41 dBm | −39 dBm | 2 dB |

At +14 dBm both receivers were overloaded and the readings were 8 dB apart.
At −9 dBm the signals are in the linear range and the readings agree to
within 2 dB. The Cardputer runs its receiver in boosted-gain mode for best
sensitivity, which overloads a little earlier than the default mode.

**For antenna and path comparisons:**

- Keep the received level below about −40 dBm. Use −9 dBm for desk tests,
  and raise the power only when the boards are far apart.
- Change one thing at a time, and swap antennas *and* positions to separate
  the antenna from the location.
- At close range, orientation, the USB cable, the case and your hand all
  move the reading by several dB.
- SNR stops rising at about +12 to +13 dB for strong signals. It is only useful near
  the noise floor, where RSSI is no longer useful.

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| "Radio busy: …" on start | Another app (LXMF Chat, LORA Tunnel, M5 LoRa or GPS app, rnsd) still has the radio. Close it and reopen PingPong. |
| Launcher icon missing | Run `systemctl --user restart APPLaunch`. This closes any open app. |
| App closes at once | Check `/tmp/cz-pingpong.err`. |
| `SX1262 BUSY stuck high` | The cap is not seated or not powered. Check `cat /sys/class/leds/ext_5v_out/brightness`. |
| Nothing received from the Heltec | Compare frequency, bandwidth and SF on both sides. The Heltec sketch must not set a different coding rate or sync word. Check that the Heltec's serial port shows `TX [n] OK`. |
| Only `RX_CRC` / `RX_HDR` events | The signal is too weak, or there is interference on the channel. 869.525 MHz is shared with Meshtastic (LongFast, MediumFast and others). |
| Heltec readings much stronger than expected | Overload at close range (section 8). |

## 10. Uninstall

```
cd ~/pp-src && ./install.sh --remove
```

This removes the app, the wrapper and the launcher entry. The CSV logs in
`~/pingpong-logs` and the settings in `~/.config/cardputerzero-pingpong` are
kept.

## Licence

This project is released under the MIT License, see [LICENSE](LICENSE).

**Third-party code in this repository:**
[`heltec/LoRa_PingPong/LoRa_PingPong.ino`](heltec/LoRa_PingPong/LoRa_PingPong.ino)
is a modified copy of the `LoRa_rx_tx` example from
[Heltec_ESP32_LoRa_v3](https://github.com/ropg/Heltec_ESP32_LoRa_v3),
© 2024 Rop Gonggrijp, MIT License. Its original copyright notice and licence
text are in [`heltec/LoRa_PingPong/LICENSE`](heltec/LoRa_PingPong/LICENSE).
The changes are listed in the sketch header and in
[`heltec/README.md`](heltec/README.md).

**Not included, installed separately, each under its own licence:** the
Arduino libraries Heltec_ESP32_LoRa_v3, RadioLib, HotButton and the ThingPulse
SSD1306 OLED driver (all MIT), and the arduino-esp32 board package
(LGPL-2.1). On the CardputerZero the app uses only Python modules and fonts
from the stock image (DejaVu fonts). Nothing from them is copied into this
repository.
