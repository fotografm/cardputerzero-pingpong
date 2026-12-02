#!/usr/bin/env python3
"""
cardputerzero-pingpong — LoRa ping pong for the M5Stack CardputerZero + Cap LoRa-1262.

On-air compatible with the Heltec V3 "LoRa_rx_tx" sketch from the
heltec_esp32_lora_v3 library (RadioLib defaults): explicit header, CRC on,
preamble 8, sync word 0x12 (private), coding rate 4/7. The payload is the
packet counter as ASCII text ("0", "1", "2", ...).

Every PAUSE seconds (or on Space/Enter) it sends the next counter value. Every
packet received is shown with RSSI/SNR. All TX and RX events go to a CSV log.

Keys
  Space / Enter   send now
  F / X  (Up/Dn)  TX power +1 / -1 dBm   (-9 .. 22)
  D / A           pause longer / shorter  (0 = only on key press)
  C               clear the list on screen
  Esc / `         quit (radio to sleep, cap released)

Options
  --snapshot FILE   render one frame to a PNG (no radio, no keyboard) and exit

Radio: SX1262 on /dev/spidev0.1 (kernel CE1), RESET GPIO26, BUSY GPIO22,
DIO1 GPIO23, TCXO 1.8 V on DIO3, RF switch on DIO2. Cap 5 V via ext_5v_out,
antenna switch = PI4IOE5V6408 (I2C1 0x43) P0 HIGH.
"""
import asyncio
import csv
import json
import math
import os
import signal
import socket
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ── radio settings (must match the Heltec sketch) ────────────────────────────
FREQ_MHZ   = 869.525
BW_KHZ     = 62.5
SF         = 8
CR         = 7          # 4/7 = RadioLib default
SYNC_WORD  = 0x12       # RadioLib private sync word -> registers 0x14 0x24
PREAMBLE   = 8
DUTY_CYCLE = 0.10       # 869.4-869.65 MHz sub-band: 10 %

DEFAULT_POWER = 14
DEFAULT_PAUSE = 60
PAUSES = [0, 5, 10, 15, 30, 60, 120, 300, 600]

# ── hardware ─────────────────────────────────────────────────────────────────
SPI_BUS, SPI_CS = 0, 1
GPIOCHIP = "/dev/gpiochip0"
PIN_RESET, PIN_BUSY, PIN_DIO1 = 26, 22, 23
CAP_5V = "/sys/class/leds/ext_5v_out/brightness"
I2C_BUS, IOEXP = 1, 0x43

FB_DEV  = "/dev/fb_lcd" if os.path.exists("/dev/fb_lcd") else "/dev/fb0"
KBD_DEV = "/dev/input/by-path/platform-3f804000.i2c-event"
W, H = 320, 170

HOME    = os.path.expanduser("~")
CFG     = os.path.join(HOME, ".config", "cardputerzero-pingpong", "config.json")
LOG_DIR = os.path.join(HOME, "pingpong-logs")

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
F_MONO   = ImageFont.truetype(FONT_DIR + "DejaVuSansMono.ttf", 11)
F_MONO_B = ImageFont.truetype(FONT_DIR + "DejaVuSansMono-Bold.ttf", 11)
F_HOST   = ImageFont.truetype(FONT_DIR + "DejaVuSansMono-Bold.ttf", 13)
F_LAST   = ImageFont.truetype(FONT_DIR + "DejaVuSansMono-Bold.ttf", 14)   # newest RX reading
F_SMALL  = ImageFont.truetype(FONT_DIR + "DejaVuSansMono.ttf", 9)

BG, BAR = (10, 10, 10), (24, 24, 32)
TEXT = (235, 235, 235)        # no pale grey: it is too faint on this LCD
GREEN, YELLOW, RED, CYAN = (102, 221, 102), (249, 226, 175), (243, 139, 168), (137, 220, 235)


def airtime_s(n_bytes, sf=SF, bw_hz=BW_KHZ * 1000, cr=CR, preamble=PREAMBLE):
    """LoRa time on air (explicit header, CRC on)."""
    t_sym = (2 ** sf) / bw_hz
    de = 1 if t_sym > 0.016 else 0
    num = max(8 * n_bytes - 4 * sf + 28 + 16, 0)
    n_payload = 8 + math.ceil(num / (4 * (sf - 2 * de))) * cr
    return (preamble + 4.25) * t_sym + n_payload * t_sym


# ── SX1262 driver (spidev + libgpiod 2) ──────────────────────────────────────
class SX1262:
    BW_CODE = {7.8: 0x00, 10.4: 0x08, 15.6: 0x01, 20.8: 0x09, 31.25: 0x02,
               41.7: 0x0A, 62.5: 0x03, 125.0: 0x04, 250.0: 0x05, 500.0: 0x06}
    IRQ_TX_DONE, IRQ_RX_DONE, IRQ_HDR_ERR, IRQ_CRC_ERR, IRQ_TIMEOUT = 0x001, 0x002, 0x020, 0x040, 0x200

    def __init__(self):
        import gpiod
        import spidev
        from gpiod.line import Direction, Value
        self._Value = Value
        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_CS)
        self.spi.max_speed_hz = 2_000_000
        self.spi.mode = 0
        self.gpio = gpiod.request_lines(GPIOCHIP, consumer="cz-pingpong", config={
            PIN_RESET: gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.ACTIVE),
            PIN_BUSY: gpiod.LineSettings(direction=Direction.INPUT),
            PIN_DIO1: gpiod.LineSettings(direction=Direction.INPUT),
        })

    # low level
    def _busy_wait(self, timeout=1.0):
        t = time.monotonic()
        while self.gpio.get_value(PIN_BUSY) == self._Value.ACTIVE:
            if time.monotonic() - t > timeout:
                raise IOError("SX1262 BUSY stuck high")
            time.sleep(0.0002)

    def cmd(self, op, data=()):
        self._busy_wait()
        self.spi.xfer2([op] + list(data))

    def read(self, op, params=(), n=1):
        self._busy_wait()
        r = self.spi.xfer2([op] + list(params) + [0] * (n + 1))
        return r[1 + len(params) + 1:]

    def write_reg(self, addr, data):
        self.cmd(0x0D, [addr >> 8, addr & 0xFF] + list(data))

    def read_reg(self, addr, n=1):
        return self.read(0x1D, [addr >> 8, addr & 0xFF], n)

    # setup
    def reset(self):
        self.gpio.set_value(PIN_RESET, self._Value.INACTIVE)
        time.sleep(0.002)
        self.gpio.set_value(PIN_RESET, self._Value.ACTIVE)
        time.sleep(0.010)
        self._busy_wait()

    def begin(self, power):
        self.reset()
        self.cmd(0x80, [0x00])                          # SetStandby RC
        status = self.read(0xC0, (), 0)                 # GetStatus (sanity: chip answers)
        self.cmd(0x97, [0x02, 0x00, 0x01, 0x40])        # DIO3 TCXO 1.8 V, 5 ms
        self.cmd(0x89, [0x7F])                          # Calibrate all
        time.sleep(0.01)
        self._busy_wait()
        self.cmd(0x07, [0x00, 0x00])                    # ClearDeviceErrors
        self.cmd(0x8A, [0x01])                          # PacketType LoRa
        self.cmd(0x96, [0x01])                          # Regulator DC-DC
        self.cmd(0x9D, [0x01])                          # DIO2 = RF switch
        self.cmd(0x98, [0xD7, 0xDB])                    # CalibrateImage 863-870 MHz
        self.cmd(0x8F, [0x00, 0x00])                    # buffer base TX 0 / RX 0
        frf = int(round(FREQ_MHZ * 1e6 * (1 << 25) / 32e6))
        self.cmd(0x86, list(frf.to_bytes(4, "big")))    # SetRfFrequency
        self.cmd(0x95, [0x04, 0x07, 0x00, 0x01])        # PaConfig SX1262 (up to +22 dBm)
        v = self.read_reg(0x08D8)[0]                    # errata 15.2: PA clamping
        self.write_reg(0x08D8, [v | 0x1E])
        self.write_reg(0x08E7, [0x38])                  # OCP 140 mA
        self.set_power(power)
        ldro = 1 if (2 ** SF) / (BW_KHZ * 1000) > 0.016 else 0
        self.cmd(0x8B, [SF, self.BW_CODE[BW_KHZ], CR - 4, ldro])   # ModulationParams
        self.set_packet(255)
        sw = ((SYNC_WORD & 0xF0) | 0x04, ((SYNC_WORD & 0x0F) << 4) | 0x04)
        self.write_reg(0x0740, sw)                      # LoRa sync word
        v = self.read_reg(0x0736)[0]                    # errata 15.4: IQ (normal)
        self.write_reg(0x0736, [v | 0x04])
        self.write_reg(0x08AC, [0x96])                  # RX boosted gain
        m = self.IRQ_TX_DONE | self.IRQ_RX_DONE | self.IRQ_HDR_ERR | self.IRQ_CRC_ERR | self.IRQ_TIMEOUT
        self.cmd(0x08, [m >> 8, m & 0xFF, m >> 8, m & 0xFF, 0, 0, 0, 0])   # DIO1 = all
        err = self.read(0x17, (), 2)                    # GetDeviceErrors
        errs = (err[0] << 8) | err[1]
        if errs & ~0x0020:                              # bit5 (XOSC start) is normal after TCXO set
            raise IOError("SX1262 device errors 0x%04X" % errs)
        self.cmd(0x07, [0x00, 0x00])
        return status

    def set_power(self, dbm):
        self.cmd(0x8E, [dbm & 0xFF, 0x04])              # TxParams, ramp 200 us

    def set_packet(self, length):
        self.cmd(0x8C, [PREAMBLE >> 8, PREAMBLE & 0xFF, 0x00, length, 0x01, 0x00])

    def irq(self):
        r = self.read(0x12, (), 2)
        return (r[0] << 8) | r[1]

    def clear_irq(self):
        self.cmd(0x02, [0x03, 0xFF])

    def start_rx(self):
        self.cmd(0x80, [0x00])
        self.set_packet(255)
        self.clear_irq()
        self.cmd(0x82, [0xFF, 0xFF, 0xFF])              # RX continuous

    def dio1(self):
        return self.gpio.get_value(PIN_DIO1) == self._Value.ACTIVE

    def poll_rx(self):
        """None, or a dict for one RX event (packet or error)."""
        if not self.dio1():
            return None
        irq = self.irq()
        self.clear_irq()
        r = self.read(0x14, (), 3)                      # GetPacketStatus
        rssi = -r[0] / 2.0
        snr = (r[1] - 256 if r[1] > 127 else r[1]) / 4.0
        if irq & self.IRQ_RX_DONE:
            length, start = self.read(0x13, (), 2)      # GetRxBufferStatus
            data = bytes(self.read(0x1E, [start], length)) if length else b""
            return {"ok": not (irq & self.IRQ_CRC_ERR), "data": data, "rssi": rssi, "snr": snr,
                    "event": "RX" if not (irq & self.IRQ_CRC_ERR) else "RX_CRC"}
        if irq & self.IRQ_HDR_ERR:
            return {"ok": False, "data": b"", "rssi": rssi, "snr": snr, "event": "RX_HDR"}
        return None

    def start_tx(self, data):
        self.cmd(0x80, [0x00])
        self.set_packet(len(data))
        self.cmd(0x0E, [0x00] + list(data))             # WriteBuffer
        self.clear_irq()
        self.cmd(0x83, [0x00, 0x00, 0x00])              # SetTx, no timeout

    def close(self):
        try:
            self.cmd(0x80, [0x00])
            self.cmd(0x84, [0x00])                      # SetSleep cold start
        except Exception:
            pass
        try:
            self.gpio.release()
        except Exception:
            pass
        try:
            self.spi.close()
        except Exception:
            pass


# ── cap power ────────────────────────────────────────────────────────────────
def cap_power_on():
    """Returns the previous 5 V state so it can be restored on exit."""
    try:
        prev = open(CAP_5V).read().strip() != "0"
    except Exception:
        prev = True
    if not prev:
        with open(CAP_5V, "w") as f:
            f.write("1")
        time.sleep(0.5)
    import smbus
    b = smbus.SMBus(I2C_BUS)
    b.write_byte_data(IOEXP, 0x03, 0x01)    # P0 output
    b.write_byte_data(IOEXP, 0x07, 0xFE)    # P0 not high-Z
    b.write_byte_data(IOEXP, 0x05, 0x01)    # P0 HIGH = antenna switch on
    b.close()
    return prev


def cap_power_restore(prev):
    if prev:
        return
    try:
        with open(CAP_5V, "w") as f:
            f.write("0")
    except Exception:
        pass


def radio_users():
    """Other processes holding the radio's SPI device open."""
    try:
        out = subprocess.run(["fuser", "/dev/spidev0.1"], capture_output=True, text=True).stdout
    except Exception:
        return []
    names = []
    for pid in out.split():
        pid = pid.strip().rstrip("acefmr")
        if pid.isdigit() and int(pid) != os.getpid():
            try:
                names.append(open("/proc/%s/comm" % pid).read().strip())
            except Exception:
                names.append(pid)
    return names


# ── state, settings, log ─────────────────────────────────────────────────────
class State:
    def __init__(self):
        self.power = DEFAULT_POWER
        self.pause = DEFAULT_PAUSE
        self.load()
        self.counter = 0
        self.sent = 0
        self.rcvd = 0
        self.errs = 0
        self.last_tx = 0.0          # monotonic
        self.min_gap = 0.0          # duty-cycle gap after the last TX
        self.lines = []             # (colour, text)
        self.toast = ""
        self.toast_until = 0.0
        self.status = "Radio starting…"
        self.fatal = ""

    def load(self):
        try:
            c = json.load(open(CFG))
            self.power = max(-9, min(22, int(c.get("power", self.power))))
            p = int(c.get("pause", self.pause))
            self.pause = p if p in PAUSES else self.pause
        except Exception:
            pass

    def save(self):
        try:
            os.makedirs(os.path.dirname(CFG), exist_ok=True)
            json.dump({"power": self.power, "pause": self.pause}, open(CFG, "w"))
        except Exception:
            pass

    def add(self, colour, text, rx=False):
        self.lines.append((colour, time.strftime("%H:%M:%S ") + text, rx))
        self.lines = self.lines[-40:]

    def show(self, text, secs=2.5):
        self.toast, self.toast_until = text, time.monotonic() + secs


class CsvLog:
    FIELDS = ["utc", "local", "event", "counter", "payload", "rssi_dbm", "snr_db",
              "tx_power_dbm", "airtime_ms", "freq_mhz", "bw_khz", "sf", "cr"]

    def __init__(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        self.path = os.path.join(LOG_DIR, "pingpong-%s.csv" % time.strftime("%Y%m%d"))
        new = not os.path.exists(self.path)
        self.f = open(self.path, "a", newline="")
        self.w = csv.DictWriter(self.f, fieldnames=self.FIELDS)
        if new:
            self.w.writeheader()

    def row(self, **kw):
        t = time.time()
        r = {"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)),
             "local": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)),
             "freq_mhz": FREQ_MHZ, "bw_khz": BW_KHZ, "sf": SF, "cr": "4/%d" % CR}
        r.update(kw)
        self.w.writerow(r)
        self.f.flush()

    def close(self):
        self.f.close()


# ── drawing ──────────────────────────────────────────────────────────────────
def ago(t):
    s = int(time.monotonic() - t)
    return "%ds" % s if s < 60 else "%dm%02ds" % (s // 60, s % 60) if s < 3600 else "%dh" % (s // 3600)


def render(st, host):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 17), fill=BAR)
    d.text((4, 1), host, font=F_HOST, fill=GREEN)
    d.text((W - 4 - F_MONO_B.getlength("PingPong " + time.strftime("%H:%M")), 3),
           "PingPong " + time.strftime("%H:%M"), font=F_MONO_B, fill=TEXT)

    d.text((4, 20), "%.3f MHz  %gk SF%d 4/%d  sync 0x%02X" % (FREQ_MHZ, BW_KHZ, SF, CR, SYNC_WORD),
           font=F_MONO_B, fill=YELLOW)
    if st.pause:
        left = max(0, st.pause - (time.monotonic() - st.last_tx)) if st.last_tx else st.pause
        left = max(left, st.min_gap - (time.monotonic() - st.last_tx)) if st.last_tx else left
        nxt = "next %ds" % math.ceil(left)
        every = "every %ds" % st.pause
    else:
        every, nxt = "manual", "Space=send"
    d.text((4, 33), "TX %+d dBm  %s  %s" % (st.power, every, nxt), font=F_MONO_B, fill=YELLOW)
    d.text((4, 46), "sent %d  rcvd %d  err %d" % (st.sent, st.rcvd, st.errs), font=F_MONO, fill=TEXT)

    # Event list (blank line above it). Oldest at the top, newest at the bottom;
    # the newest good RX reading is drawn larger. Filled from the bottom up.
    TOP, BOTTOM = 65, 156
    newest_rx = max((i for i, ln in enumerate(st.lines) if ln[2]), default=-1)
    y = BOTTOM
    for i in range(len(st.lines) - 1, -1, -1):
        colour, text, _ = st.lines[i]
        font, h = (F_LAST, 18) if i == newest_rx else (F_MONO, 13)
        if y - h < TOP:
            break
        y -= h
        while font.getlength(text) > W - 8:
            text = text[:-1]
        d.text((4, y), text, font=font, fill=colour)
    d.text((4, 158), "Spc send  F/X pwr  D/A pause  C clear  Esc quit", font=F_SMALL, fill=TEXT)

    msg = st.fatal or (st.toast if st.toast and time.monotonic() < st.toast_until else "")
    if msg:
        lines = [msg[i:i + 40] for i in range(0, len(msg), 40)][:4]
        h = 10 + 14 * len(lines)
        y0 = (H - h) // 2
        d.rectangle((14, y0, W - 14, y0 + h), fill=(40, 30, 30) if st.fatal else (30, 40, 30),
                    outline=RED if st.fatal else GREEN)
        for i, ln in enumerate(lines):
            d.text((22, y0 + 5 + 14 * i), ln, font=F_MONO_B, fill=RED if st.fatal else GREEN)
    return img


def to_rgb565(img):
    a = np.asarray(img, dtype=np.uint16)
    v = ((a[:, :, 0] >> 3) << 11) | ((a[:, :, 1] >> 2) << 5) | (a[:, :, 2] >> 3)
    return v.astype("<u2").tobytes()


# ── app ──────────────────────────────────────────────────────────────────────
class App:
    def __init__(self):
        self.st = State()
        self.host = socket.gethostname()
        self.radio = None
        self.log = None
        self.cap_prev = True
        self.quit = asyncio.Event()
        self.dirty = asyncio.Event()
        self.send_now = False

    def mark(self):
        self.dirty.set()

    def open_radio(self):
        users = radio_users()
        if users:
            raise IOError("Radio busy: %s. Close it, then reopen PingPong." % ", ".join(sorted(set(users))))
        self.cap_prev = cap_power_on()
        self.radio = SX1262()
        self.radio.begin(self.st.power)
        self.radio.start_rx()

    async def transmit(self):
        st, r = self.st, self.radio
        payload = str(st.counter).encode()
        r.start_tx(payload)
        t0 = time.monotonic()
        limit = airtime_s(len(payload)) + 2.0
        ok = False
        while time.monotonic() - t0 < limit:
            if r.dio1() and r.irq() & SX1262.IRQ_TX_DONE:
                ok = True
                break
            await asyncio.sleep(0.005)
        dt = time.monotonic() - t0
        r.start_rx()
        st.last_tx = time.monotonic()
        air = airtime_s(len(payload))
        st.min_gap = air / DUTY_CYCLE            # TX + quiet time = airtime / 10 %
        if ok:
            st.sent += 1
            st.add(YELLOW, "TX #%d ok %d ms %+ddBm" % (st.counter, round(dt * 1000), st.power))
            self.log.row(event="TX", counter=st.counter, payload=payload.decode(),
                         tx_power_dbm=st.power, airtime_ms=round(air * 1000, 1))
            st.counter += 1
        else:
            st.add(RED, "TX #%d failed (no TxDone)" % st.counter)
            self.log.row(event="TX_FAIL", counter=st.counter, payload=payload.decode(),
                         tx_power_dbm=st.power)
        self.mark()

    async def radio_loop(self):
        st = self.st
        while not self.quit.is_set():
            ev = self.radio.poll_rx()
            if ev:
                txt = ev["data"].decode("ascii", "replace")
                if ev["event"] == "RX":
                    st.rcvd += 1
                    st.add(CYAN, "RX #%s %.1f dBm SNR %.2f" % (txt[:10], ev["rssi"], ev["snr"]), rx=True)
                else:
                    st.errs += 1
                    st.add(RED, "%s %.1f dBm SNR %.2f" % (ev["event"], ev["rssi"], ev["snr"]))
                self.log.row(event=ev["event"], payload=txt, rssi_dbm=ev["rssi"], snr_db=ev["snr"],
                             counter=txt if txt.isdigit() else "")
                self.mark()
            since = time.monotonic() - st.last_tx if st.last_tx else 1e9
            legal = since >= st.min_gap
            due = st.pause and since >= st.pause
            if self.send_now:
                self.send_now = False
                if legal:
                    await self.transmit()
                else:
                    st.show("Duty cycle 10%%: wait %ds" % math.ceil(st.min_gap - since))
                    self.mark()
            elif due and legal:
                await self.transmit()
            await asyncio.sleep(0.02)

    async def on_key(self, n):
        st = self.st
        if n in ("ESC", "GRAVE"):
            self.quit.set()
            return
        if st.fatal:
            self.quit.set()
            return
        if n in ("SPACE", "ENTER"):
            self.send_now = True
        elif n in ("F", "UP"):
            st.power = min(22, st.power + 1)
            self.radio.set_power(st.power)
            st.save()
            st.show("TX power %+d dBm" % st.power, 1.2)
        elif n in ("X", "DOWN"):
            st.power = max(-9, st.power - 1)
            self.radio.set_power(st.power)
            st.save()
            st.show("TX power %+d dBm" % st.power, 1.2)
        elif n in ("D", "A", "RIGHT", "LEFT"):
            i = PAUSES.index(st.pause)
            i = min(len(PAUSES) - 1, i + 1) if n in ("D", "RIGHT") else max(0, i - 1)
            st.pause = PAUSES[i]
            st.save()
            st.show("Pause %s" % ("%d s" % st.pause if st.pause else "0 = manual only"), 1.2)
        elif n == "C":
            st.lines = []
        self.mark()

    async def kbd_loop(self):
        import evdev
        from evdev import ecodes
        dev = evdev.InputDevice(KBD_DEV)
        try:
            dev.grab()
        except Exception:
            pass
        try:
            async for ev in dev.async_read_loop():
                if ev.type != ecodes.EV_KEY or ev.value not in (1, 2):
                    continue
                n = ecodes.KEY.get(ev.code, str(ev.code))
                n = (n[0] if isinstance(n, (list, tuple)) else n).replace("KEY_", "")
                await self.on_key(n)
                if self.quit.is_set():
                    break
        finally:
            try:
                dev.ungrab()
            except Exception:
                pass

    async def render_loop(self):
        last = 0.0
        while not self.quit.is_set():
            try:
                await asyncio.wait_for(self.dirty.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass
            if not self.dirty.is_set() and time.monotonic() - last < 1.0:
                continue
            self.dirty.clear()
            last = time.monotonic()
            self.fb.seek(0)
            self.fb.write(to_rgb565(render(self.st, self.host)))
            await asyncio.sleep(0.03)

    async def run(self):
        loop = asyncio.get_running_loop()
        for s in (signal.SIGTERM, signal.SIGHUP):
            loop.add_signal_handler(s, self.quit.set)
        self.fb = open(FB_DEV, "r+b", buffering=0)
        tasks = [asyncio.create_task(self.render_loop()), asyncio.create_task(self.kbd_loop())]
        try:
            self.open_radio()
            self.log = CsvLog()
            self.st.add(GREEN, "radio up, log %s" % os.path.basename(self.log.path))
            self.mark()
            tasks.append(asyncio.create_task(self.radio_loop()))
        except Exception as e:
            self.st.fatal = "%s  (any key quits)" % e
            self.mark()
        await self.quit.wait()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.shutdown()

    def shutdown(self):
        if self.radio:
            self.radio.close()
            self.radio = None
            cap_power_restore(self.cap_prev)
        if self.log:
            self.log.close()
        try:
            self.fb.seek(0)
            self.fb.write(b"\x00" * (W * H * 2))
            self.fb.close()
        except Exception:
            pass


def main():
    if "--snapshot" in sys.argv:
        st = State()
        st.sent, st.rcvd, st.last_tx = 7, 5, time.monotonic() - 20
        st.add(YELLOW, "TX #6 ok 141 ms +14dBm")
        st.add(CYAN, "RX #41 -40.5 dBm SNR 12.25", rx=True)
        st.add(YELLOW, "TX #6 ok 119 ms -9dBm")
        st.add(RED, "RX_CRC -118.0 dBm SNR -14.25")
        st.add(YELLOW, "TX #7 ok 119 ms -9dBm")
        st.add(CYAN, "RX #42 -39.0 dBm SNR 12.50", rx=True)
        render(st, socket.gethostname()).save(sys.argv[sys.argv.index("--snapshot") + 1])
        return
    app = App()
    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        app.shutdown()


if __name__ == "__main__":
    main()
