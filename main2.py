import re
import math
import sys
import os
import json
import time
import socket
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
    QHBoxLayout, QGridLayout, QFrame, QDialog, QLineEdit, QMessageBox,
    QProgressBar, QComboBox, QInputDialog, QStackedWidget
)

APP_DIR = Path.home() / ".vyra"
APP_DIR.mkdir(exist_ok=True)
CONFIG_FILE = APP_DIR / "config.json"

DEFAULT_CONFIG = {"theme": "Cyan", "countdown_title": "Next event", "countdown_date": ""}

def load_config():
    try:
        return {**DEFAULT_CONFIG, **json.loads(CONFIG_FILE.read_text())}
    except Exception:
        return DEFAULT_CONFIG.copy()

def save_config(config):
    CONFIG_FILE.write_text(json.dumps(config, indent=2))

def http_get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "VYRA-Dashboard/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()

class Worker(QThread):
    finished_data = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task

    def run(self):
        try:
            self.finished_data.emit(self.task())
        except Exception as exc:
            self.failed.emit(str(exc))

def weather_task():
    url = ("https://api.open-meteo.com/v1/forecast?latitude=43.7315&longitude=-79.7624"
           "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min&timezone=America%2FToronto&forecast_days=5")
    data = json.loads(http_get(url))
    current = data["current"]
    codes = {
        0: "Clear sky", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Freezing fog", 51: "Light drizzle", 53: "Drizzle",
        55: "Heavy drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
        71: "Light snow", 73: "Snow", 75: "Heavy snow", 80: "Rain showers",
        81: "Showers", 82: "Heavy showers", 95: "Thunderstorm", 99: "Storm"
    }
    days = []
    for i, day in enumerate(data["daily"]["time"]):
        days.append(
            f'{datetime.strptime(day, "%Y-%m-%d").strftime("%a %b %d")}   '
            f'{codes.get(data["daily"]["weather_code"][i], "Weather")}   '
            f'{data["daily"]["temperature_2m_max"][i]:.0f}° / '
            f'{data["daily"]["temperature_2m_min"][i]:.0f}°'
        )
    return {
        "temp": round(current["temperature_2m"]),
        "feels": round(current["apparent_temperature"]),
        "humidity": current["relative_humidity_2m"],
        "wind": round(current["wind_speed_10m"]),
        "desc": codes.get(current["weather_code"], "Current conditions"),
        "days": days
    }

def network_info():
    hostname = socket.gethostname()
    try:
        ip = socket.gethostbyname(hostname)
    except Exception:
        ip = "Unavailable"
    try:
        with open("/proc/net/wireless") as f:
            lines = f.readlines()[2:]
        wifi = "Not detected"
        if lines:
            fields = lines[0].split()
            wifi = f"{float(fields[2].rstrip('.')):.0f}/70 signal"
    except Exception:
        wifi = "Not available"
    return hostname, ip, wifi

class CalculatorDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VYRA • Calculator")
        self.setMinimumSize(440, 560)
        self.expression = ""

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.display = QLabel("0")
        self.display.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.display.setMinimumHeight(86)
        self.display.setWordWrap(True)
        self.display.setStyleSheet(
            "font-size: 34px; font-weight: 600; padding: 14px; "
            "background: rgba(255,255,255,0.06); border-radius: 14px;"
        )
        layout.addWidget(self.display)

        self.result = QLabel("Tap the buttons to calculate")
        self.result.setObjectName("subtitle")
        self.result.setAlignment(Qt.AlignRight)
        layout.addWidget(self.result)

        keys = [
            ["AC", "⌫", "%", "÷"],
            ["7", "8", "9", "×"],
            ["4", "5", "6", "−"],
            ["1", "2", "3", "+"],
            ["±", "0", ".", "="],
        ]

        grid = QGridLayout()
        grid.setSpacing(8)
        for row, key_row in enumerate(keys):
            for col, key in enumerate(key_row):
                button = QPushButton(key)
                button.setMinimumSize(76, 72)
                button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
                button.setStyleSheet(
                    "font-size: 25px; font-weight: 600; "
                    "border-radius: 14px; padding: 8px;"
                )
                button.clicked.connect(lambda checked=False, value=key: self.press(value))
                grid.addWidget(button, row, col)
        layout.addLayout(grid)

    def press(self, key):
        if key == "AC":
            self.expression = ""
            self.result.setText("Cleared")
        elif key == "⌫":
            self.expression = self.expression[:-1]
        elif key == "=":
            self.calculate()
            return
        elif key == "±":
            if self.expression and self.expression[-1].isdigit():
                # Toggle the sign of the current number.
                match = re.search(r"(\d+(?:\.\d*)?)$", self.expression)
                if match:
                    number = match.group(1)
                    before = self.expression[:match.start()]
                    if before.endswith("-") and (len(before) == 1 or before[-2] in "+−×÷*/("):
                        before = before[:-1]
                    else:
                        before += "-"
                    self.expression = before + number
        elif key == "%":
            if self.expression and self.expression[-1].isdigit():
                self.expression += "/100"
        else:
            mapped = {"÷": "/", "×": "*", "−": "-"}
            self.expression += mapped.get(key, key)

        self.display.setText(self.expression or "0")

    def calculate(self):
        expression = self.expression.strip()
        allowed = set("0123456789+-*/(). ")
        if not expression or any(ch not in allowed for ch in expression):
            self.result.setText("Enter a valid calculation.")
            return
        try:
            value = eval(expression, {"__builtins__": {}}, {})
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Invalid result")
            shown = f"{value:.10g}"
            self.result.setText("= " + shown)
            self.expression = shown
            self.display.setText(shown)
        except Exception:
            self.result.setText("Cannot calculate that.")

class CountdownDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VYRA • Event countdown")
        self.setMinimumSize(460, 260)
        config = load_config()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("EVENT NAME"))
        self.name = QLineEdit(config.get("countdown_title", "Next event"))
        layout.addWidget(self.name)
        layout.addWidget(QLabel("DATE AND TIME  (YYYY-MM-DD HH:MM)"))
        self.date = QLineEdit(config.get("countdown_date", ""))
        self.date.setPlaceholderText("2027-01-01 00:00")
        layout.addWidget(self.date)
        self.output = QLabel("Set an event to start the countdown.")
        self.output.setObjectName("subtitle")
        layout.addWidget(self.output)
        save = QPushButton("SAVE COUNTDOWN")
        save.clicked.connect(self.save)
        layout.addWidget(save)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_countdown)
        self.timer.start(1000)
        self.update_countdown()

    def save(self):
        try:
            datetime.strptime(self.date.text().strip(), "%Y-%m-%d %H:%M")
            config = load_config()
            config["countdown_title"] = self.name.text().strip() or "Next event"
            config["countdown_date"] = self.date.text().strip()
            save_config(config)
            self.update_countdown()
        except ValueError:
            self.output.setText("Date format should be YYYY-MM-DD HH:MM.")

    def update_countdown(self):
        try:
            target = datetime.strptime(self.date.text().strip(), "%Y-%m-%d %H:%M")
            delta = target - datetime.now()
            seconds = int(delta.total_seconds())
            if seconds < 0:
                self.output.setText("That event has passed.")
            else:
                days, rem = divmod(seconds, 86400)
                hours, rem = divmod(rem, 3600)
                minutes, secs = divmod(rem, 60)
                self.output.setText(f"{self.name.text()}:  {days}d  {hours:02d}h  {minutes:02d}m  {secs:02d}s")
        except Exception:
            self.output.setText("Set an event date and time to begin.")

class StopwatchDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VYRA • Stopwatch")
        self.setMinimumSize(400, 220)
        self.elapsed = 0
        self.running = False
        layout = QVBoxLayout(self)
        self.label = QLabel("00:00.0")
        self.label.setObjectName("clock")
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)
        row = QHBoxLayout()
        start = QPushButton("START / PAUSE")
        start.clicked.connect(self.toggle)
        reset = QPushButton("RESET")
        reset.clicked.connect(self.reset)
        row.addWidget(start)
        row.addWidget(reset)
        layout.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)

    def toggle(self):
        self.running = not self.running

    def reset(self):
        self.running = False
        self.elapsed = 0
        self.render()

    def tick(self):
        if self.running:
            self.elapsed += 0.1
            self.render()

    def render(self):
        minutes, rem = divmod(self.elapsed, 60)
        self.label.setText(f"{int(minutes):02d}:{rem:04.1f}")

class Dashboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VYRA")
        self.setMinimumSize(900, 600)
        self.config = load_config()
        self.weather_data = None
        self._cpu_prev = None
        self.focus_seconds = 25 * 60
        self.focus_running = False
        self.init_ui()
        self.apply_theme(self.config.get("theme", "Cyan"))
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(1000)
        self.system_timer = QTimer(self)
        self.system_timer.timeout.connect(self.update_system)
        self.system_timer.start(3000)
        self.focus_timer = QTimer(self)
        self.focus_timer.timeout.connect(self.focus_tick)
        self.focus_timer.start(1000)
        self.update_clock()
        self.update_system()
        self.refresh_weather()
        self.weather_refresh_timer = QTimer(self)
        self.weather_refresh_timer.timeout.connect(self.refresh_weather)
        self.weather_refresh_timer.start(15 * 60 * 1000)

    def init_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(10)

        top = QHBoxLayout()
        brand = QLabel("VYRA")
        brand.setObjectName("brand")
        sub = QLabel("PERSONAL DASHBOARD  /  BRAMPTON, ON")
        sub.setObjectName("muted")
        top.addWidget(brand)
        top.addWidget(sub)
        top.addStretch()
        theme = QComboBox()
        theme.addItems(["Cyan", "Violet", "Amber", "Monochrome"])
        theme.setCurrentText(self.config.get("theme", "Cyan"))
        theme.currentTextChanged.connect(self.change_theme)
        top.addWidget(QLabel("THEME"))
        top.addWidget(theme)
        outer.addLayout(top)

        grid = QGridLayout()
        grid.setSpacing(10)
        outer.addLayout(grid, 1)

        clock_card = self.card()
        c = QVBoxLayout(clock_card)
        c.addWidget(self.section("LOCAL TIME"))
        self.clock = QLabel("--:--")
        self.clock.setObjectName("clock")
        c.addWidget(self.clock)
        self.date = QLabel("")
        self.date.setObjectName("date")
        c.addWidget(self.date)
        c.addStretch()
        c.addWidget(self.section("FOCUS TIMER"))
        self.timer_label = QLabel("25:00")
        self.timer_label.setObjectName("timer")
        c.addWidget(self.timer_label)
        timer_row = QHBoxLayout()
        self.timer_start = QPushButton("START")
        self.timer_start.clicked.connect(self.toggle_focus)
        reset = QPushButton("RESET")
        reset.clicked.connect(self.reset_focus)
        timer_row.addWidget(self.timer_start)
        timer_row.addWidget(reset)
        c.addLayout(timer_row)
        grid.addWidget(clock_card, 0, 0)

        weather_card = self.card()
        w = QVBoxLayout(weather_card)
        w.addWidget(self.section("BRAMPTON WEATHER"))
        self.weather_temp = QLabel("--°")
        self.weather_temp.setObjectName("weatherTemp")
        w.addWidget(self.weather_temp)
        self.weather_desc = QLabel("Loading local conditions…")
        self.weather_desc.setObjectName("subtitle")
        w.addWidget(self.weather_desc)
        self.weather_details = QLabel("Feels like --°  •  Humidity --%  •  Wind -- km/h")
        self.weather_details.setObjectName("muted")
        w.addWidget(self.weather_details)
        self.forecast = QLabel("")
        self.forecast.setObjectName("forecast")
        self.forecast.setWordWrap(True)
        w.addWidget(self.forecast, 1)
        refresh = QPushButton("REFRESH WEATHER")
        refresh.clicked.connect(self.refresh_weather)
        w.addWidget(refresh)
        grid.addWidget(weather_card, 0, 1)

        system_card = self.card()
        s = QVBoxLayout(system_card)
        s.addWidget(self.section("SYSTEM STATUS"))
        self.cpu_label = QLabel("CPU  --%")
        self.ram_label = QLabel("RAM  --%")
        self.temp_label = QLabel("TEMP  --°C")
        self.uptime_label = QLabel("UPTIME  --")
        for label in (self.cpu_label, self.ram_label, self.temp_label, self.uptime_label):
            label.setObjectName("stat")
            s.addWidget(label)
        self.cpu_bar = QProgressBar()
        self.cpu_bar.setTextVisible(False)
        self.ram_bar = QProgressBar()
        self.ram_bar.setTextVisible(False)
        s.addWidget(self.cpu_bar)
        s.addWidget(self.ram_bar)
        grid.addWidget(system_card, 1, 0)

        network_card = self.card()
        n = QVBoxLayout(network_card)
        n.addWidget(self.section("NETWORK"))
        self.hostname_label = QLabel("DEVICE  --")
        self.ip_label = QLabel("IP ADDRESS  --")
        self.wifi_label = QLabel("WI-FI  --")
        for label in (self.hostname_label, self.ip_label, self.wifi_label):
            label.setObjectName("stat")
            label.setWordWrap(True)
            n.addWidget(label)
        n.addStretch()
        network_refresh = QPushButton("REFRESH NETWORK")
        network_refresh.clicked.connect(self.update_network)
        n.addWidget(network_refresh)
        grid.addWidget(network_card, 1, 1)

        tools_row = QHBoxLayout()
        for title, callback in [
            ("CALCULATOR", self.open_calculator),
            ("STOPWATCH", self.open_stopwatch),
            ("EVENT COUNTDOWN", self.open_countdown),
            ("SCREEN SAVER", self.toggle_screensaver),
        ]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            tools_row.addWidget(button)
        outer.addLayout(tools_row)

        bottom = QHBoxLayout()
        self.status = QLabel("VYRA ONLINE  •  WEATHER UPDATES EVERY 15 MIN")
        self.status.setObjectName("muted")
        bottom.addWidget(self.status, 1)
        shutdown = QPushButton("SHUT DOWN")
        shutdown.clicked.connect(self.shutdown_pi)
        restart = QPushButton("RESTART")
        restart.clicked.connect(self.restart_pi)
        bottom.addWidget(restart)
        bottom.addWidget(shutdown)
        outer.addLayout(bottom)
        self.update_network()

    def card(self):
        frame = QFrame()
        frame.setObjectName("card")
        return frame

    def section(self, text):
        label = QLabel(text)
        label.setObjectName("sectionTitle")
        return label

    def update_clock(self):
        now = datetime.now()
        self.clock.setText(now.strftime("%I:%M").lstrip("0"))
        self.date.setText(now.strftime("%A  •  %B %d, %Y").upper())

    def refresh_weather(self):
        self.weather_desc.setText("Updating weather…")
        self.weather_worker = Worker(weather_task, self)
        self.weather_worker.finished_data.connect(self.show_weather)
        self.weather_worker.failed.connect(lambda err: self.weather_desc.setText("Weather unavailable • " + err[:65]))
        self.weather_worker.start()

    def show_weather(self, data):
        self.weather_data = data
        self.weather_temp.setText(f'{data["temp"]}°C')
        self.weather_desc.setText(data["desc"])
        self.weather_details.setText(
            f'Feels like {data["feels"]}°  •  Humidity {data["humidity"]}%  •  Wind {data["wind"]} km/h'
        )
        self.forecast.setText("5-DAY OUTLOOK\n" + "\n".join(data["days"]))

    def update_system(self):
        try:
            with open("/proc/stat") as f:
                vals = list(map(int, f.readline().split()[1:]))
            idle = vals[3] + vals[4]
            total = sum(vals)
            cpu_percent = 0
            if self._cpu_prev:
                dt = total - self._cpu_prev[0]
                di = idle - self._cpu_prev[1]
                cpu_percent = 100 * (dt - di) / dt if dt else 0
            self._cpu_prev = (total, idle)
            mem = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    key, value = line.split(":")
                    mem[key] = int(value.strip().split()[0])
            ram = 100 * (mem["MemTotal"] - mem["MemAvailable"]) / mem["MemTotal"]
            temp = "--"
            temp_path = "/sys/class/thermal/thermal_zone0/temp"
            if os.path.exists(temp_path):
                with open(temp_path) as f:
                    temp = f'{int(f.read().strip()) / 1000:.0f}'
            uptime_seconds = float(open("/proc/uptime").read().split()[0])
            uptime = f"{int(uptime_seconds // 3600)}h {int((uptime_seconds % 3600) // 60)}m"
            self.cpu_label.setText(f"CPU  {cpu_percent:.0f}%")
            self.ram_label.setText(f"RAM  {ram:.0f}%")
            self.temp_label.setText(f"TEMPERATURE  {temp}°C")
            self.uptime_label.setText(f"UPTIME  {uptime}")
            self.cpu_bar.setValue(int(cpu_percent))
            self.ram_bar.setValue(int(ram))
        except Exception:
            self.status.setText("SYSTEM MONITOR UNAVAILABLE")

    def update_network(self):
        hostname, ip, wifi = network_info()
        self.hostname_label.setText(f"DEVICE  {hostname}")
        self.ip_label.setText(f"IP ADDRESS  {ip}")
        self.wifi_label.setText(f"WI-FI  {wifi}")

    def toggle_focus(self):
        self.focus_running = not self.focus_running
        self.timer_start.setText("PAUSE" if self.focus_running else "RESUME")

    def reset_focus(self):
        self.focus_running = False
        self.focus_seconds = 25 * 60
        self.timer_start.setText("START")
        self.update_focus_label()

    def focus_tick(self):
        if self.focus_running and self.focus_seconds > 0:
            self.focus_seconds -= 1
            if self.focus_seconds == 0:
                self.focus_running = False
                self.timer_start.setText("START")
                QApplication.beep()
        self.update_focus_label()

    def update_focus_label(self):
        self.timer_label.setText(f"{self.focus_seconds // 60:02d}:{self.focus_seconds % 60:02d}")

    def open_calculator(self):
        CalculatorDialog(self).exec_()

    def open_stopwatch(self):
        StopwatchDialog(self).exec_()

    def open_countdown(self):
        CountdownDialog(self).exec_()

    def change_theme(self, theme):
        self.config["theme"] = theme
        save_config(self.config)
        self.apply_theme(theme)

    def apply_theme(self, theme):
        accents = {
            "Cyan": ("#65d9ff", "#087ba5", "#39c5f4"),
            "Violet": ("#c4a0ff", "#6740a5", "#a982ff"),
            "Amber": ("#ffc66d", "#9b6418", "#f4b84f"),
            "Monochrome": ("#e5eaf0", "#4b5968", "#aab5c1")
        }
        accent, button, border = accents.get(theme, accents["Cyan"])
        self.setStyleSheet(STYLE.replace("@ACCENT@", accent).replace("@BUTTON@", button).replace("@BORDER@", border))

    def toggle_screensaver(self):
        if getattr(self, "screensaver", False):
            self.screensaver = False
            self.centralWidget().show()
            if hasattr(self, "screensaver_widget"):
                self.screensaver_widget.close()
            return
        self.screensaver = True
        self.centralWidget().hide()
        self.screensaver_widget = QWidget()
        self.screensaver_widget.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.screensaver_widget.setStyleSheet("background:#020811;")
        layout = QVBoxLayout(self.screensaver_widget)
        self.screen_clock = QLabel()
        self.screen_clock.setStyleSheet("color:#65d9ff;font-size:100px;font-weight:800;")
        self.screen_clock.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.screen_clock)
        self.screen_date = QLabel()
        self.screen_date.setStyleSheet("color:#8ca8bf;font-size:22px;")
        self.screen_date.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.screen_date)
        self.screensaver_timer = QTimer(self)
        self.screensaver_timer.timeout.connect(self.update_screensaver)
        self.screensaver_timer.start(1000)
        self.update_screensaver()
        self.screensaver_widget.showFullScreen()
        self.screensaver_widget.mousePressEvent = lambda event: self.toggle_screensaver()
        self.screensaver_widget.keyPressEvent = lambda event: self.toggle_screensaver()

    def update_screensaver(self):
        if getattr(self, "screensaver", False):
            now = datetime.now()
            self.screen_clock.setText(now.strftime("%I:%M").lstrip("0"))
            self.screen_date.setText(now.strftime("%A, %B %d").upper())

    def run_power_command(self, command, label):
        answer = QMessageBox.question(self, "Confirm", f"{label} the Raspberry Pi?")
        if answer == QMessageBox.Yes:
            try:
                subprocess.Popen(command)
            except Exception as exc:
                QMessageBox.warning(self, "VYRA", f"Could not {label.lower()}: {exc}")

    def shutdown_pi(self):
        self.run_power_command(["shutdown", "-h", "now"], "Shut down")

    def restart_pi(self):
        self.run_power_command(["shutdown", "-r", "now"], "Restart")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if getattr(self, "screensaver", False):
                self.toggle_screensaver()
            else:
                self.showNormal()
        else:
            super().keyPressEvent(event)

STYLE = """
QMainWindow, QWidget { background:#07111f; color:#eaf4ff; font-family:'DejaVu Sans'; }
QFrame#card { background:#0d1c2d; border:1px solid @BORDER@; border-radius:15px; }
QLabel#brand { color:@ACCENT@; font-size:26px; font-weight:900; letter-spacing:5px; }
QLabel#muted { color:#8ca8bf; font-size:12px; }
QLabel#sectionTitle { color:@ACCENT@; font-size:12px; font-weight:800; letter-spacing:2px; }
QLabel#clock { font-size:65px; font-weight:800; color:#f3f8ff; }
QLabel#date { color:#9db6cc; font-size:13px; }
QLabel#weatherTemp { font-size:52px; font-weight:800; color:#f3f8ff; }
QLabel#subtitle { font-size:17px; color:@ACCENT@; font-weight:700; }
QLabel#forecast { font-size:12px; color:#c4d6e6; }
QLabel#timer { font-size:38px; font-weight:800; color:#f3f8ff; }
QLabel#stat { color:#d5e7f5; font-size:15px; padding:5px; }
QProgressBar { background:#081522; border:0; border-radius:5px; height:8px; }
QProgressBar::chunk { background:@ACCENT@; border-radius:5px; }
QPushButton { background:#14283c; color:#d9edff; border:1px solid @BORDER@; border-radius:9px; padding:10px 12px; font-size:11px; font-weight:700; }
QPushButton:pressed { background:@BUTTON@; }
QLineEdit, QComboBox { background:#081522; color:#f2f7ff; border:1px solid @BORDER@; border-radius:8px; padding:10px; font-size:15px; }
QMessageBox { background:#0d1c2d; }
"""

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("VYRA")
    window = Dashboard()
    window.showFullScreen()
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()
