#!/usr/bin/env python3
"""
Car cluster dashboard v2 for Raspberry Pi 4B + 5" display.

Start-up flow
    1. MODE SELECT  : tap NORMAL or SAFE DRIVE   (keys: N / S)
    2. SAFE CHECK   : (safe mode only) simulated seatbelt + door check -> ALL SECURE
    3. DASHBOARD    : fuel, battery, speed, navigation
                      Safe mode also enforces a speed limit.

Reads lines from the ESP32 over USB serial:
    {"fuel_adc":..,"fuel_pct":..,"batt_adc":..,"batt_voltage":..,"batt_pct":..,
     "speed_adc":..,"speed_kmh":..}
    N,M|remaining time|remaining dist|ETA|next-turn dist|instruction
    N,M|                                   navigation ended

Run:   python3 dashboard_v2.py
       python3 dashboard_v2.py --port /dev/ttyUSB0
       python3 dashboard_v2.py --mode safe       (skip the mode screen)
       python3 dashboard_v2.py --demo            (fake data, no ESP32)
       python3 dashboard_v2.py --windowed        (test on a desktop)
Keys:  N normal, S safe, M back to mode screen, Q / Esc quit.
Touch: tap the mode chip in the header to go back to the mode screen,
       tap the X in the top-right corner to quit.
"""
import argparse
import json
import math
import threading
import time
from datetime import datetime

import pygame

# ----------------------------------------------------------------- settings
FUEL_RAW_EMPTY = 0
FUEL_RAW_FULL = 4095
BATT_RAW_MIN = 0
BATT_RAW_MAX = 4095
BATT_V_MIN = 10.5
BATT_V_MAX = 12.6

LOW_FUEL_PCT = 15
LOW_BATT_V = 11.5

SAFE_SPEED_LIMIT_KMH = 40      # speed limit enforced in SAFE DRIVE mode
SPEED_MAX_KMH = 120            # right end of the speed bar (same as the ESP32)

# Simulated checks shown in safe mode: (label, text shown when OK)
CHECKS = [
    ("Seatbelts", "Fastened"),
    ("Doors", "Locked"),
    ("Speed limit", f"{SAFE_SPEED_LIMIT_KMH} km/h set"),
]
CHECK_STEP_SECONDS = 1.6       # time spent "checking" each item
SAFE_HOLD_SECONDS = 2.0        # how long ALL SECURE stays on screen

BAUD = 115200
STALE_SECONDS = 2.0
NAV_STALE_SECONDS = 20.0

# --------------------------------------------------------------------- palette
BG = (12, 14, 20)
PANEL = (24, 28, 38)
TRACK = (45, 50, 64)
TEXT = (235, 238, 245)
DIM = (130, 138, 156)
GREEN = (60, 220, 120)
AMBER = (255, 190, 50)
RED = (255, 70, 70)
BLUE = (70, 170, 255)

W, H = 800, 480

CHIP_RECT = pygame.Rect(200, 9, 150, 32)
NORMAL_RECT = pygame.Rect(60, 130, 300, 260)
SAFE_RECT = pygame.Rect(440, 130, 300, 260)


# ------------------------------------------------------------------- shared data
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.fuel_pct = 0.0
        self.batt_pct = 0.0
        self.batt_voltage = BATT_V_MIN
        self.speed_kmh = 0.0
        self.nav = None
        self.nav_time = 0.0
        self.last_update = 0.0
        self.port = "-"

    def update(self, fuel_pct=None, batt_pct=None, batt_voltage=None,
               speed_kmh=None, nav=None):
        with self.lock:
            sensor = False
            if fuel_pct is not None:
                self.fuel_pct = max(0.0, min(100.0, fuel_pct))
                sensor = True
            if batt_pct is not None:
                self.batt_pct = max(0.0, min(100.0, batt_pct))
                sensor = True
            if batt_voltage is not None:
                self.batt_voltage = max(0.0, float(batt_voltage))
                sensor = True
            if speed_kmh is not None:
                self.speed_kmh = max(0.0, float(speed_kmh))
                sensor = True
            if sensor:
                self.last_update = time.time()
            if nav is not None:
                self.nav = nav or None
                self.nav_time = time.time()

    def snapshot(self):
        with self.lock:
            nav = self.nav
            if nav and time.time() - self.nav_time > NAV_STALE_SECONDS:
                nav = None
            return (self.fuel_pct, self.batt_pct, self.batt_voltage,
                    self.speed_kmh, nav, self.last_update, self.port)


def scale(raw, lo, hi):
    return 0.0 if hi == lo else (raw - lo) * 100.0 / (hi - lo)


def parse_nav(payload):
    """M|time|dist|eta|next_dist|instruction -> dict ({} = cleared)."""
    if payload.startswith("M|"):
        f = (payload.split("|") + [""] * 6)[1:6]
        d = dict(time=f[0].strip(), dist=f[1].strip(), eta=f[2].strip(),
                 next_dist=f[3].strip(), text=f[4].strip())
        return d if any(d.values()) else {}
    return dict(time="", dist="", eta="", next_dist="", text=payload.strip())


def eta_remaining(eta):
    """Time left until an ETA like '11:47 am' (Pi clock must be correct)."""
    txt = eta.replace("\u202f", " ").replace("\u00a0", " ").strip().upper()
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M"):
        try:
            t = datetime.strptime(txt, fmt)
        except ValueError:
            continue
        now = datetime.now()
        target = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        mins = math.ceil((target - now).total_seconds() / 60)
        if mins < 0:
            mins += 24 * 60
        h, m = divmod(mins, 60)
        return f"{h} hr {m} min" if h else f"{m} min"
    return ""


def parse_line(line, state):
    line = line.strip()
    if not line:
        return
    if line.startswith("{"):
        try:
            d = json.loads(line)
            speed = d.get("speed_kmh")
            speed = float(speed) if isinstance(speed, (int, float)) else None
            if "fuel_pct" in d and "batt_pct" in d and "batt_voltage" in d:
                state.update(fuel_pct=float(d["fuel_pct"]),
                             batt_pct=float(d["batt_pct"]),
                             batt_voltage=float(d["batt_voltage"]),
                             speed_kmh=speed)
            else:                                   # older raw-ADC format
                bp = scale(d["batt"], BATT_RAW_MIN, BATT_RAW_MAX)
                state.update(
                    fuel_pct=scale(d["fuel"], FUEL_RAW_EMPTY, FUEL_RAW_FULL),
                    batt_pct=bp,
                    batt_voltage=BATT_V_MIN + bp / 100.0 * (BATT_V_MAX - BATT_V_MIN),
                    speed_kmh=speed)
        except (ValueError, KeyError, TypeError):
            pass
    elif line.startswith("G,"):
        try:
            _, f, b = line.split(",")[:3]
            state.update(fuel_pct=float(f), batt_pct=float(b))
        except ValueError:
            pass
    elif line.startswith("N,"):
        state.update(nav=parse_nav(line[2:]))


# ------------------------------------------------------------------ serial thread
def find_port():
    """Only USB serial devices count. The Pi's own /dev/ttyS0 is NOT the ESP32."""
    from serial.tools import list_ports
    for p in sorted(list_ports.comports(), key=lambda x: x.device):
        if "ttyUSB" in p.device or "ttyACM" in p.device:
            return p.device
    return None


def serial_worker(state, port_arg, stop):
    import serial
    while not stop.is_set():
        port = port_arg or find_port()
        if not port:
            state.port = "searching..."
            time.sleep(1)
            continue
        try:
            with serial.Serial(port, BAUD, timeout=1) as ser:
                state.port = port
                while not stop.is_set():
                    raw = ser.readline()
                    if raw:
                        parse_line(raw.decode("utf-8", errors="ignore"), state)
        except (serial.SerialException, OSError):
            state.port = "reconnecting..."
            time.sleep(1)


def demo_worker(state, stop):
    state.port = "DEMO"
    t = 0.0
    while not stop.is_set():
        bp = 60 + 38 * math.sin(t * 0.4 + 1)
        state.update(fuel_pct=50 + 48 * math.sin(t * 0.25),
                     batt_pct=bp,
                     batt_voltage=BATT_V_MIN + max(0, min(100, bp)) / 100.0
                     * (BATT_V_MAX - BATT_V_MIN),
                     speed_kmh=35 + 35 * math.sin(t * 0.3))
        if int(t) % 8 < 4:
            state.update(nav=parse_nav(
                "M|12 min|5.3 km|10:45 AM|200 m|Turn left onto MG Road"))
        else:
            state.update(nav=parse_nav(
                "M|11 min|5.0 km|10:44 AM|1.2 km|Continue straight on NH 32"))
        t += 0.05
        time.sleep(0.05)


# ----------------------------------------------------------------------- drawing
START_A, SWEEP = 225, 270


def arc_points(cx, cy, r, a0, a1, steps):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
             cy - r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
            for i in range(steps + 1)]


def thick_arc(surf, color, cx, cy, r, thick, a0, a1):
    if abs(a1 - a0) < 0.5:
        return
    steps = max(2, int(abs(a1 - a0) / 3))
    outer = arc_points(cx, cy, r, a0, a1, steps)
    inner = arc_points(cx, cy, r - thick, a0, a1, steps)
    pygame.draw.polygon(surf, color, outer + inner[::-1])


def level_color(pct, warn, crit):
    if pct <= crit:
        return RED
    if pct <= warn:
        return AMBER
    return GREEN


def draw_gauge(surf, fonts, cx, cy, r, frac, color, label, big, small, ticks):
    thick_arc(surf, TRACK, cx, cy, r, 22, START_A, START_A - SWEEP)
    thick_arc(surf, color, cx, cy, r, 22, START_A, START_A - SWEEP * frac)
    for i in range(ticks + 1):
        a = math.radians(START_A - SWEEP * i / ticks)
        pygame.draw.line(
            surf, DIM,
            (cx + (r + 8) * math.cos(a), cy - (r + 8) * math.sin(a)),
            (cx + (r + 16) * math.cos(a), cy - (r + 16) * math.sin(a)), 2)
    t = fonts["huge"].render(big, True, TEXT)
    surf.blit(t, t.get_rect(center=(cx, cy - 6)))
    t = fonts["small"].render(small, True, DIM)
    surf.blit(t, t.get_rect(center=(cx, cy + 38)))
    t = fonts["med"].render(label, True, color)
    surf.blit(t, t.get_rect(center=(cx, cy + r + 36)))


def rotate_pts(pts, cx, cy, deg):
    a = math.radians(deg)
    return [(cx + (x - cx) * math.cos(a) + (y - cy) * math.sin(a),
             cy - (x - cx) * math.sin(a) + (y - cy) * math.cos(a))
            for x, y in pts]


def arrow_angle(text):
    t = text.lower()
    if "u-turn" in t or "u turn" in t:
        return 180
    if "left" in t:
        return 90
    if "right" in t:
        return -90
    return 0


def wrap(font, msg, width, max_lines):
    lines, cur = [], ""
    for w in msg.split():
        trial = (cur + " " + w).strip()
        if font.size(trial)[0] <= width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def draw_check(surf, color, cx, cy, size, width=5):
    pts = [(cx - size * 0.5, cy), (cx - size * 0.1, cy + size * 0.4),
           (cx + size * 0.55, cy - size * 0.4)]
    pygame.draw.lines(surf, color, False, pts, width)


def draw_shield(surf, color, cx, cy, w, h, width=0):
    pts = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2),
           (cx + w / 2, cy + h * 0.1), (cx, cy + h / 2),
           (cx - w / 2, cy + h * 0.1)]
    pygame.draw.polygon(surf, color, pts, width)


def draw_wheel(surf, color, cx, cy, r):
    pygame.draw.circle(surf, color, (cx, cy), r, 6)
    pygame.draw.circle(surf, color, (cx, cy), r // 4)
    for ang in (180, 0, 270):
        a = math.radians(ang)
        pygame.draw.line(surf, color, (cx, cy),
                         (cx + (r - 3) * math.cos(a), cy - (r - 3) * math.sin(a)), 6)


def draw_text_fit(surf, fonts, text, rect, color, names=("med", "small", "tiny")):
    for n in names:
        t = fonts[n].render(text, True, color)
        if t.get_width() <= rect.width - 12 or n == names[-1]:
            surf.blit(t, t.get_rect(center=rect.center))
            return


def draw_header(surf, fonts, connected, mode):
    pygame.draw.rect(surf, PANEL, (0, 0, W, 50))
    surf.blit(fonts["med"].render("CAR CLUSTER", True, TEXT), (20, 14))
    if mode:
        col = GREEN if mode == "safe" else BLUE
        pygame.draw.rect(surf, BG, CHIP_RECT, border_radius=16)
        pygame.draw.rect(surf, col, CHIP_RECT, width=2, border_radius=16)
        t = fonts["small"].render("SAFE DRIVE" if mode == "safe" else "NORMAL",
                                  True, col)
        surf.blit(t, t.get_rect(center=CHIP_RECT.center))
    dot = GREEN if connected else RED
    pygame.draw.circle(surf, dot, (W - 230, 25), 8)
    surf.blit(fonts["small"].render("LIVE" if connected else "NO SIGNAL", True, dot),
              (W - 215, 15))
    surf.blit(fonts["small"].render(time.strftime("%H:%M"), True, TEXT), (W - 120, 15))
    t = fonts["big"].render("X", True, DIM)
    surf.blit(t, t.get_rect(center=(W - 28, 25)))


# ---- screen 1: mode select
def draw_mode_select(surf, fonts):
    surf.fill(BG)
    draw_header(surf, fonts, True, None)
    t = fonts["big"].render("Select driving mode", True, TEXT)
    surf.blit(t, t.get_rect(center=(W // 2, 92)))

    for rect, col, title, lines, icon in (
        (NORMAL_RECT, BLUE, "NORMAL", ["Usual driving", "Full dashboard"], "wheel"),
        (SAFE_RECT, GREEN, "SAFE DRIVE",
         ["Pregnant passenger", "or kids aboard",
          f"Speed limit {SAFE_SPEED_LIMIT_KMH} km/h"], "shield"),
    ):
        pygame.draw.rect(surf, PANEL, rect, border_radius=20)
        pygame.draw.rect(surf, col, rect, width=3, border_radius=20)
        cx = rect.centerx
        if icon == "wheel":
            draw_wheel(surf, col, cx, rect.y + 62, 34)
        else:
            draw_shield(surf, col, cx, rect.y + 62, 62, 72, 6)
            draw_check(surf, col, cx, rect.y + 62, 34, 6)
        t = fonts["big"].render(title, True, col)
        surf.blit(t, t.get_rect(center=(cx, rect.y + 132)))
        y = rect.y + 176
        for i, ln in enumerate(lines):
            c = DIM if i == len(lines) - 1 and icon == "shield" else TEXT
            t = fonts["small"].render(ln, True, c)
            surf.blit(t, t.get_rect(center=(cx, y)))
            y += 27
    t = fonts["small"].render("Tap a mode to continue      keys: N = Normal   S = Safe",
                              True, DIM)
    surf.blit(t, t.get_rect(center=(W // 2, 440)))


# ---- screen 2: safe-drive checks (simulated, no real sensors)
def check_total_seconds():
    return len(CHECKS) * CHECK_STEP_SECONDS + SAFE_HOLD_SECONDS


def draw_safe_check(surf, fonts, elapsed):
    surf.fill(BG)
    draw_header(surf, fonts, True, "safe")
    panel = pygame.Rect(150, 68, 500, 350)
    pygame.draw.rect(surf, PANEL, panel, border_radius=20)

    draw_shield(surf, GREEN, 215, 112, 34, 40, 4)
    t = fonts["big"].render("SAFE DRIVE MODE", True, TEXT)
    surf.blit(t, t.get_rect(midleft=(245, 110)))
    pygame.draw.line(surf, TRACK, (panel.x + 24, 150), (panel.right - 24, 150), 2)

    all_done = elapsed >= len(CHECKS) * CHECK_STEP_SECONDS
    y = 190
    for i, (label, ok_text) in enumerate(CHECKS):
        start = i * CHECK_STEP_SECONDS
        done = elapsed >= start + CHECK_STEP_SECONDS
        checking = (not done) and elapsed >= start
        surf.blit(fonts["med"].render(label, True, TEXT if (done or checking) else DIM),
                  (210, y - 11))
        if done:
            draw_check(surf, GREEN, 580, y, 22, 4)
            r = fonts["med"].render(ok_text, True, GREEN)
            surf.blit(r, r.get_rect(midright=(560, y)))
        elif checking:
            dots = "." * (1 + int(elapsed * 3) % 3)
            r = fonts["med"].render("Checking" + dots, True, AMBER)
            surf.blit(r, r.get_rect(midright=(610, y)))
        else:
            r = fonts["med"].render("waiting", True, DIM)
            surf.blit(r, r.get_rect(midright=(610, y)))
        y += 52

    if all_done:
        bar = pygame.Rect(panel.x + 30, 322, panel.width - 60, 76)
        pygame.draw.rect(surf, GREEN, bar, border_radius=14)
        draw_check(surf, BG, bar.x + 46, bar.centery, 30, 6)
        t2 = fonts["big"].render("ALL SECURE", True, BG)
        surf.blit(t2, t2.get_rect(midleft=(bar.x + 90, bar.centery - 12)))
        t3 = fonts["tiny"].render("Safe drive mode active", True, BG)
        surf.blit(t3, t3.get_rect(midleft=(bar.x + 92, bar.centery + 21)))


# ---- screen 3: dashboard
def draw_nav(surf, fonts, rect, nav):
    pygame.draw.rect(surf, PANEL, rect, border_radius=18)
    cx = rect.centerx
    t = fonts["tiny"].render("NAVIGATION", True, DIM)
    surf.blit(t, t.get_rect(center=(cx, rect.y + 18)))

    if not nav:
        t = fonts["med"].render("Waiting for phone...", True, DIM)
        surf.blit(t, t.get_rect(center=(cx, rect.centery)))
        return

    ax, ay = rect.x + 48, rect.y + 66
    arrow = [(ax, ay - 26), (ax + 24, ay + 2), (ax + 9, ay + 2),
             (ax + 9, ay + 26), (ax - 9, ay + 26), (ax - 9, ay + 2),
             (ax - 24, ay + 2)]
    pygame.draw.polygon(surf, BLUE,
                        rotate_pts(arrow, ax, ay, arrow_angle(nav["text"])))
    t = fonts["big"].render(nav["next_dist"] or "--", True, TEXT)
    surf.blit(t, t.get_rect(center=(rect.x + 160, ay)))

    y = rect.y + 108
    for ln in wrap(fonts["small"], nav["text"], rect.width - 24, 2):
        t = fonts["small"].render(ln, True, TEXT)
        surf.blit(t, t.get_rect(center=(cx, y)))
        y += 24

    pygame.draw.line(surf, TRACK, (rect.x + 16, rect.y + 160),
                     (rect.right - 16, rect.y + 160), 2)
    y = rect.y + 184
    time_left = nav["time"] or eta_remaining(nav["eta"])
    for label, val in (("TIME", time_left), ("DIST", nav["dist"]),
                       ("ETA", nav["eta"])):
        t = fonts["tiny"].render(label, True, DIM)
        surf.blit(t, (rect.x + 20, y - 8))
        t = fonts["med"].render(val or "--", True, TEXT)
        surf.blit(t, t.get_rect(midright=(rect.right - 20, y)))
        y += 28


def speed_status(speed, mode):
    """Returns (colour, over_limit) for the speed readout."""
    if mode == "safe":
        if speed > SAFE_SPEED_LIMIT_KMH:
            return RED, True
        if speed >= 0.9 * SAFE_SPEED_LIMIT_KMH:
            return AMBER, False
    return TEXT, False


def draw_speed(surf, fonts, rect, speed, mode):
    pygame.draw.rect(surf, PANEL, rect, border_radius=18)
    col, over = speed_status(speed, mode)
    surf.blit(fonts["tiny"].render("SPEED", True, DIM), (rect.x + 16, rect.y + 8))

    num = fonts["huge"].render(f"{speed:.0f}", True, col)
    surf.blit(num, (rect.x + 16, rect.y + 27))
    surf.blit(fonts["small"].render("km/h", True, DIM),
              (rect.x + 16 + num.get_width() + 8, rect.y + 62))

    if mode == "safe":
        t = fonts["tiny"].render("LIMIT", True, GREEN)
        surf.blit(t, t.get_rect(midright=(rect.right - 16, rect.y + 16)))
        t = fonts["med"].render(f"{SAFE_SPEED_LIMIT_KMH}", True, GREEN)
        surf.blit(t, t.get_rect(midright=(rect.right - 16, rect.y + 38)))

    bar = pygame.Rect(rect.x + 16, rect.y + 88, rect.width - 32, 6)
    pygame.draw.rect(surf, TRACK, bar, border_radius=3)
    frac = max(0.0, min(1.0, speed / SPEED_MAX_KMH))
    if frac > 0:
        fill = bar.copy()
        fill.width = max(6, int(bar.width * frac))
        pygame.draw.rect(surf, RED if over else (AMBER if col == AMBER else GREEN),
                         fill, border_radius=3)
    if mode == "safe":
        lx = bar.x + int(bar.width * SAFE_SPEED_LIMIT_KMH / SPEED_MAX_KMH)
        pygame.draw.line(surf, AMBER, (lx, bar.y - 5), (lx, bar.bottom + 5), 3)


def draw_dashboard(surf, fonts, mode, fuel_s, batt_s, batt_v, speed_s, nav,
                   connected, frame, port):
    surf.fill(BG)
    draw_header(surf, fonts, connected, mode)

    low_batt_pct = scale(LOW_BATT_V, BATT_V_MIN, BATT_V_MAX)
    fuel_col = level_color(fuel_s, LOW_FUEL_PCT * 2, LOW_FUEL_PCT)
    batt_col = level_color(batt_s, low_batt_pct + 15, low_batt_pct)
    if not connected:
        fuel_col = batt_col = DIM
    draw_gauge(surf, fonts, 140, 255, 105, fuel_s / 100.0, fuel_col,
               "FUEL", f"{fuel_s:.0f}%", "E            F", 4)
    draw_gauge(surf, fonts, 660, 255, 105, batt_s / 100.0, batt_col,
               "BATTERY", f"{batt_v:.1f}V", f"{batt_s:.0f}%", 4)

    draw_nav(surf, fonts, pygame.Rect(280, 60, 240, 256), nav)
    draw_speed(surf, fonts, pygame.Rect(280, 324, 240, 102), speed_s, mode)

    warn = []
    if connected and mode == "safe" and speed_s > SAFE_SPEED_LIMIT_KMH:
        warn.append("OVER SPEED LIMIT")
    if connected and fuel_s <= LOW_FUEL_PCT:
        warn.append("LOW FUEL")
    if connected and batt_v <= LOW_BATT_V:
        warn.append("LOW BATTERY")
    if warn and (frame // 15) % 2 == 0:
        bar = pygame.Rect(280, 434, 240, 38)
        pygame.draw.rect(surf, RED, bar, border_radius=12)
        draw_text_fit(surf, fonts, warn[(frame // 45) % len(warn)], bar,
                      (255, 255, 255))

    surf.blit(fonts["tiny"].render(f"Serial: {port}", True, DIM), (20, H - 28))


def fit_rect(dw, dh):
    """Where the 800x480 canvas lands on the real screen."""
    if abs((dw / dh) - (W / H)) / (W / H) < 0.06:
        return pygame.Rect(0, 0, dw, dh)
    k = min(dw / W, dh / H)
    nw, nh = int(W * k), int(H * k)
    return pygame.Rect((dw - nw) // 2, (dh - nh) // 2, nw, nh)


def make_fonts():
    return {"huge": pygame.font.Font(None, 76), "big": pygame.font.Font(None, 54),
            "med": pygame.font.Font(None, 32), "small": pygame.font.Font(None, 26),
            "tiny": pygame.font.Font(None, 22)}


# ------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--windowed", action="store_true")
    ap.add_argument("--mode", choices=["ask", "normal", "safe"], default="ask")
    ap.add_argument("--shot", help="save a screenshot to this path and exit")
    args = ap.parse_args()

    state = State()
    stop = threading.Event()
    if args.demo:
        threading.Thread(target=demo_worker, args=(state, stop), daemon=True).start()
    else:
        threading.Thread(target=serial_worker, args=(state, args.port, stop),
                         daemon=True).start()

    pygame.init()
    if args.windowed:
        display = pygame.display.set_mode((W, H))
    else:
        display = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    screen = pygame.Surface((W, H))
    dest = fit_rect(*display.get_size())
    pygame.display.set_caption("Car Cluster")
    pygame.mouse.set_visible(args.windowed)
    clock = pygame.time.Clock()
    fonts = make_fonts()

    # ui: "select" -> ("check" if safe) -> "dash"
    mode = None if args.mode == "ask" else args.mode
    ui = "select" if mode is None else ("check" if mode == "safe" else "dash")
    check_start = time.time()

    def choose(m):
        nonlocal mode, ui, check_start
        mode = m
        if m == "safe":
            ui, check_start = "check", time.time()
        else:
            ui = "dash"

    fuel_s = batt_s = speed_s = 0.0
    batt_v_s = None
    frame = 0
    running = True
    while running:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE, pygame.K_q):
                    running = False
                elif e.key == pygame.K_m:
                    mode, ui = None, "select"
                elif ui == "select" and e.key == pygame.K_n:
                    choose("normal")
                elif ui == "select" and e.key == pygame.K_s:
                    choose("safe")
            elif e.type == pygame.MOUSEBUTTONDOWN:
                mx = (e.pos[0] - dest.x) * W / dest.w     # screen -> canvas coords
                my = (e.pos[1] - dest.y) * H / dest.h
                if mx > W - 60 and my < 50:
                    running = False
                elif ui == "select":
                    if NORMAL_RECT.collidepoint(mx, my):
                        choose("normal")
                    elif SAFE_RECT.collidepoint(mx, my):
                        choose("safe")
                elif ui == "dash" and CHIP_RECT.collidepoint(mx, my):
                    mode, ui = None, "select"

        fuel, batt, batt_voltage, speed, nav, last, port = state.snapshot()
        connected = (time.time() - last) < STALE_SECONDS
        fuel_s += (fuel - fuel_s) * 0.15
        batt_s += (batt - batt_s) * 0.15
        speed_s += (speed - speed_s) * 0.25
        if batt_v_s is None:
            batt_v_s = batt_voltage
        batt_v_s += (batt_voltage - batt_v_s) * 0.15

        if ui == "select":
            draw_mode_select(screen, fonts)
        elif ui == "check":
            t = time.time() - check_start
            draw_safe_check(screen, fonts, t)
            if t >= check_total_seconds():
                ui = "dash"
        else:
            draw_dashboard(screen, fonts, mode, fuel_s, batt_s, batt_v_s,
                           speed_s, nav, connected, frame, port)

        if dest.size == (W, H) and dest.topleft == (0, 0):
            display.blit(screen, (0, 0))
        else:
            if dest.topleft != (0, 0):
                display.fill((0, 0, 0))
            display.blit(pygame.transform.smoothscale(screen, dest.size), dest.topleft)
        pygame.display.flip()
        clock.tick(30)
        frame += 1
        if args.shot and frame > 90:
            pygame.image.save(screen, args.shot)
            break

    stop.set()
    pygame.quit()


if __name__ == "__main__":
    main()
