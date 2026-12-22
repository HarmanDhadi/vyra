import sys, os, time, json, sqlite3, platform, subprocess
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import quote
from xml.etree import ElementTree as ET

from PyQt5.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QVBoxLayout,
    QHBoxLayout, QGridLayout, QFrame, QTextEdit, QLineEdit, QDialog,
    QScrollArea, QMessageBox, QProgressBar
)

APP_DIR = Path.home() / ".vyra"
APP_DIR.mkdir(exist_ok=True)
CONFIG_FILE = APP_DIR / "config.json"
DB_FILE = APP_DIR / "notes.db"
CACHE_FILE = APP_DIR / "cache.json"

DEFAULT_CONFIG = {"gemini_api_key": "", "gemini_model": "gemini-2.5-flash"}

def load_config():
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2))
    try:
        return {**DEFAULT_CONFIG, **json.loads(CONFIG_FILE.read_text())}
    except Exception:
        return DEFAULT_CONFIG.copy()

def http_get(url, timeout=8):
    req = Request(url, headers={"User-Agent": "VYRA-Dashboard/1.0"})
    with urlopen(req, timeout=timeout) as response:
        return response.read()

def init_db():
    with sqlite3.connect(DB_FILE) as db:
        db.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL, created TEXT NOT NULL)")

def save_note(body):
    with sqlite3.connect(DB_FILE) as db:
        db.execute("INSERT INTO notes(body, created) VALUES (?, ?)", (body, datetime.now().isoformat(timespec="minutes")))

def get_notes():
    with sqlite3.connect(DB_FILE) as db:
        return db.execute("SELECT body, created FROM notes ORDER BY id DESC LIMIT 50").fetchall()

class Worker(QThread):
    finished_data = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task

    def run(self):
        try:
            self.finished_data.emit(self.task())
        except Exception as e:
            self.failed.emit(str(e))

def weather_task():
    # Brampton, Ontario
    url = "https://api.open-meteo.com/v1/forecast?latitude=43.7315&longitude=-79.7624&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m&daily=weather_code,temperature_2m_max,temperature_2m_min&timezone=America%2FToronto&forecast_days=3"
    data = json.loads(http_get(url))
    current = data["current"]
    codes = {
        0:"Clear", 1:"Mostly clear", 2:"Partly cloudy", 3:"Overcast",
        45:"Fog", 48:"Freezing fog", 51:"Light drizzle", 53:"Drizzle",
        55:"Heavy drizzle", 61:"Light rain", 63:"Rain", 65:"Heavy rain",
        71:"Light snow", 73:"Snow", 75:"Heavy snow", 80:"Rain showers",
        81:"Showers", 82:"Heavy showers", 95:"Thunderstorm", 99:"Storm"
    }
    desc = codes.get(current["weather_code"], "Conditions")
    days = []
    for i, day in enumerate(data["daily"]["time"]):
        days.append(f'{day[5:]}  •  {codes.get(data["daily"]["weather_code"][i], "Weather")}  •  '
                    f'{data["daily"]["temperature_2m_max"][i]:.0f}° / {data["daily"]["temperature_2m_min"][i]:.0f}°')
    return {"temp": round(current["temperature_2m"]), "feels": round(current["apparent_temperature"]),
            "humidity": current["relative_humidity_2m"], "wind": round(current["wind_speed_10m"]),
            "desc": desc, "days": days}

def news_task():
    url = "https://www.cbc.ca/cmlink/rss-topstories"
    root = ET.fromstring(http_get(url))
    items = []
    for item in root.findall(".//item")[:10]:
        title = item.findtext("title", "CBC headline")
        link = item.findtext("link", "")
        summary = item.findtext("description", "")
        items.append({"title": title, "link": link, "summary": summary})
    return items

def gemini_task(prompt, history):
    config = load_config()
    key = config.get("gemini_api_key", "").strip()
    if not key:
        raise RuntimeError("Gemini API key not set. Open Settings and add your key.")
    model = config.get("gemini_model", "gemini-2.5-flash")
    contents = []
    for role, text in history[-8:]:
        contents.append({"role": "user" if role == "user" else "model", "parts": [{"text": text}]})
    contents.append({"role": "user", "parts": [{"text": prompt}]})
    payload = json.dumps({"contents": contents, "generationConfig": {"temperature": 0.7, "maxOutputTokens": 700}}).encode()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={quote(key)}"
    req = Request(url, data=payload, headers={"Content-Type": "application/json", "User-Agent": "VYRA"})
    response = json.loads(urlopen(req, timeout=35).read())
    try:
        return response["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        raise RuntimeError(response.get("error", {}).get("message", "Gemini returned no response."))

class NotesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VYRA • Quick Notes")
        self.setMinimumSize(650, 520)
        layout = QVBoxLayout(self)
        self.editor = QTextEdit()
        self.editor.setPlaceholderText("Write a note…")
        layout.addWidget(self.editor)
        save = QPushButton("SAVE NOTE")
        save.clicked.connect(self.save)
        layout.addWidget(save)
        self.list = QLabel()
        self.list.setWordWrap(True)
        layout.addWidget(self.list)
        self.refresh()

    def refresh(self):
        rows = get_notes()
        self.list.setText("\n\n".join(f"• {date}\n{body}" for body, date in rows) or "No saved notes yet.")

    def save(self):
        body = self.editor.toPlainText().strip()
        if body:
            save_note(body)
            self.editor.clear()
            self.refresh()

class AIDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VYRA AI")
        self.setMinimumSize(760, 620)
        self.history = []
        layout = QVBoxLayout(self)
        self.heading = QLabel("VYRA  /  GEMINI ASSISTANT")
        self.heading.setObjectName("sectionTitle")
        layout.addWidget(self.heading)
        self.chat = QTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setPlaceholderText("Ask VYRA anything…")
        layout.addWidget(self.chat, 1)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Type your message…")
        self.input.returnPressed.connect(self.send)
        row.addWidget(self.input, 1)
        self.send_btn = QPushButton("SEND")
        self.send_btn.clicked.connect(self.send)
        row.addWidget(self.send_btn)
        layout.addLayout(row)
        self.status = QLabel("Responses are shown as text.")
        layout.addWidget(self.status)

    def send(self):
        prompt = self.input.text().strip()
        if not prompt:
            return
        self.input.clear()
        self.chat.append(f'<p style="color:#65d9ff"><b>YOU</b><br>{prompt}</p>')
        self.history.append(("user", prompt))
        self.status.setText("VYRA is thinking…")
        self.send_btn.setEnabled(False)
        history = self.history[:-1]
        self.worker = Worker(lambda: gemini_task(prompt, history))
        self.worker.finished_data.connect(self.answer)
        self.worker.failed.connect(self.error)
        self.worker.start()

    def answer(self, text):
        self.chat.append(f'<p style="color:#f1f5ff"><b>VYRA</b><br>{text.replace(chr(10), "<br>")}</p>')
        self.history.append(("model", text))
        self.status.setText("Ready.")
        self.send_btn.setEnabled(True)

    def error(self, message):
        self.chat.append(f'<p style="color:#ff8b8b"><b>ERROR</b><br>{message}</p>')
        self.status.setText("Ready.")
        self.send_btn.setEnabled(True)

class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VYRA Settings")
        self.setMinimumSize(600, 260)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Gemini API key (saved locally in ~/.vyra/config.json):"))
        self.key = QLineEdit(load_config().get("gemini_api_key", ""))
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Paste Gemini API key")
        layout.addWidget(self.key)
        layout.addWidget(QLabel("Model: gemini-2.5-flash"))
        save = QPushButton("SAVE SETTINGS")
        save.clicked.connect(self.save)
        layout.addWidget(save)
        self.note = QLabel("Keep your API key private. Requests require internet.")
        layout.addWidget(self.note)

    def save(self):
        config = load_config()
        config["gemini_api_key"] = self.key.text().strip()
        CONFIG_FILE.write_text(json.dumps(config, indent=2))
        self.note.setText("Saved.")
        QTimer.singleShot(700, self.accept)

class Dashboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VYRA")
        self.setMinimumSize(1000, 650)
        self.setStyleSheet(STYLE)
        self.weather_data = None
        self.news_data = []
        self.last_weather = 0
        self.last_news = 0
        self.init_ui()
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(1000)
        self.system_timer = QTimer(self)
        self.system_timer.timeout.connect(self.update_system)
        self.system_timer.start(5000)
        self.update_clock()
        self.update_system()
        self.refresh_weather()
        self.refresh_news()

    def init_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(14)

        top = QHBoxLayout()
        brand = QLabel("VYRA")
        brand.setObjectName("brand")
        sub = QLabel("PERSONAL SMART DISPLAY  /  BRAMPTON, ON")
        sub.setObjectName("muted")
        top.addWidget(brand)
        top.addWidget(sub)
        top.addStretch()
        settings = QPushButton("⚙ SETTINGS")
        settings.clicked.connect(lambda: SettingsDialog(self).exec_())
        top.addWidget(settings)
        outer.addLayout(top)

        grid = QGridLayout()
        grid.setSpacing(14)
        outer.addLayout(grid, 1)

        clock_card = self.card()
        c = QVBoxLayout(clock_card)
        c.addWidget(self.section("LOCAL TIME"))
        self.clock = QLabel("00:00")
        self.clock.setObjectName("clock")
        self.clock.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        c.addWidget(self.clock)
        self.date = QLabel("")
        self.date.setObjectName("date")
        c.addWidget(self.date)
        c.addStretch()
        self.focus_label = QLabel("FOCUS TIMER")
        self.focus_label.setObjectName("sectionTitle")
        c.addWidget(self.focus_label)
        self.timer_label = QLabel("25:00")
        self.timer_label.setObjectName("timer")
        c.addWidget(self.timer_label)
        timerrow = QHBoxLayout()
        self.timer_start = QPushButton("START")
        self.timer_start.clicked.connect(self.toggle_focus)
        timer_reset = QPushButton("RESET")
        timer_reset.clicked.connect(self.reset_focus)
        timerrow.addWidget(self.timer_start)
        timerrow.addWidget(timer_reset)
        c.addLayout(timerrow)
        grid.addWidget(clock_card, 0, 0, 1, 1)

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
        grid.addWidget(weather_card, 0, 1, 1, 1)

        news_card = self.card()
        n = QVBoxLayout(news_card)
        n.addWidget(self.section("CBC NEWS  /  TOP STORIES"))
        self.news_scroll = QScrollArea()
        self.news_scroll.setWidgetResizable(True)
        self.news_scroll.setFrameShape(QFrame.NoFrame)
        self.news_content = QWidget()
        self.news_layout = QVBoxLayout(self.news_content)
        self.news_layout.setAlignment(Qt.AlignTop)
        self.news_scroll.setWidget(self.news_content)
        n.addWidget(self.news_scroll, 1)
        news_refresh = QPushButton("REFRESH HEADLINES")
        news_refresh.clicked.connect(self.refresh_news)
        n.addWidget(news_refresh)
        grid.addWidget(news_card, 1, 0, 1, 2)

        bottom = QHBoxLayout()
        self.system_label = QLabel("SYSTEM  •  Checking…")
        self.system_label.setObjectName("muted")
        bottom.addWidget(self.system_label, 1)
        ai = QPushButton("✦ OPEN VYRA AI")
        ai.setObjectName("primary")
        ai.clicked.connect(lambda: AIDialog(self).exec_())
        bottom.addWidget(ai)
        notes = QPushButton("QUICK NOTES")
        notes.clicked.connect(lambda: NotesDialog(self).exec_())
        bottom.addWidget(notes)
        outer.addLayout(bottom)

        self.focus_seconds = 25 * 60
        self.focus_running = False
        self.focus_timer = QTimer(self)
        self.focus_timer.timeout.connect(self.focus_tick)
        self.focus_timer.start(1000)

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
        self.weather_worker = Worker(weather_task)
        self.weather_worker.finished_data.connect(self.show_weather)
        self.weather_worker.failed.connect(lambda e: self.weather_desc.setText("Weather unavailable • " + e[:80]))
        self.weather_worker.start()

    def show_weather(self, data):
        self.weather_data = data
        self.weather_temp.setText(f'{data["temp"]}°C')
        self.weather_desc.setText(data["desc"])
        self.weather_details.setText(f'Feels like {data["feels"]}°  •  Humidity {data["humidity"]}%  •  Wind {data["wind"]} km/h')
        self.forecast.setText("3-DAY OUTLOOK\n" + "\n".join(data["days"]))
        self.last_weather = time.time()

    def refresh_news(self):
        self.news_worker = Worker(news_task)
        self.news_worker.finished_data.connect(self.show_news)
        self.news_worker.failed.connect(lambda e: self.add_news_error(e))
        self.news_worker.start()

    def clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def show_news(self, items):
        self.news_data = items
        self.clear_layout(self.news_layout)
        for item in items:
            title = QLabel("• " + item["title"])
            title.setObjectName("headline")
            title.setWordWrap(True)
            title.setMinimumHeight(42)
            self.news_layout.addWidget(title)
            if item["summary"]:
                summary = QLabel(item["summary"])
                summary.setObjectName("muted")
                summary.setWordWrap(True)
                self.news_layout.addWidget(summary)
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setObjectName("rule")
            self.news_layout.addWidget(line)
        self.last_news = time.time()

    def add_news_error(self, error):
        if not self.news_data:
            label = QLabel("CBC feed temporarily unavailable.\nCheck your internet connection.")
            label.setObjectName("muted")
            self.news_layout.addWidget(label)

    def update_system(self):
        try:
            with open("/proc/stat") as f:
                cpu = f.readline().split()
            vals = list(map(int, cpu[1:]))
            idle = vals[3] + vals[4]
            total = sum(vals)
            if hasattr(self, "_cpu_prev"):
                dt = total - self._cpu_prev[0]
                di = idle - self._cpu_prev[1]
                cpu_percent = 100 * (dt - di) / dt if dt else 0
            else:
                cpu_percent = 0
            self._cpu_prev = (total, idle)
            mem = {}
            for line in open("/proc/meminfo"):
                k, v = line.split(":")
                mem[k] = int(v.strip().split()[0])
            ram = 100 * (mem["MemTotal"] - mem["MemAvailable"]) / mem["MemTotal"]
            temp = "--"
            for path in ("/sys/class/thermal/thermal_zone0/temp",):
                if os.path.exists(path):
                    temp = f'{int(open(path).read().strip()) / 1000:.0f}°C'
            uptime = float(open("/proc/uptime").read().split()[0])
            up = f"{int(uptime // 3600)}h {int((uptime % 3600) // 60)}m"
            self.system_label.setText(f"SYSTEM  •  CPU {cpu_percent:.0f}%  •  RAM {ram:.0f}%  •  {temp}  •  UP {up}")
        except Exception:
            self.system_label.setText("SYSTEM  •  Monitor unavailable")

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
        self.update_focus_label()

    def update_focus_label(self):
        self.timer_label.setText(f"{self.focus_seconds // 60:02d}:{self.focus_seconds % 60:02d}")

STYLE = """
QMainWindow, QWidget { background:#07111f; color:#eaf4ff; font-family:'DejaVu Sans'; }
QFrame#card { background:#0d1c2d; border:1px solid #19344b; border-radius:16px; }
QLabel#brand { color:#65d9ff; font-size:28px; font-weight:900; letter-spacing:5px; }
QLabel#muted { color:#8ca8bf; font-size:13px; }
QLabel#sectionTitle { color:#65d9ff; font-size:13px; font-weight:800; letter-spacing:2px; }
QLabel#clock { font-size:76px; font-weight:800; color:#f3f8ff; }
QLabel#date { color:#9db6cc; font-size:16px; }
QLabel#weatherTemp { font-size:58px; font-weight:800; color:#f3f8ff; }
QLabel#subtitle { font-size:20px; color:#65d9ff; font-weight:700; }
QLabel#forecast { font-size:14px; line-height:1.5; color:#c4d6e6; }
QLabel#timer { font-size:42px; font-weight:800; color:#f3f8ff; }
QLabel#headline { font-size:17px; font-weight:700; color:#eaf4ff; padding-top:6px; }
QLabel#rule { color:#1b344a; }
QPushButton { background:#14283c; color:#d9edff; border:1px solid #24445e; border-radius:10px; padding:12px 16px; font-size:13px; font-weight:700; }
QPushButton:pressed { background:#1b4965; }
QPushButton#primary { background:#087ba5; border:1px solid #39c5f4; color:white; font-size:15px; padding:15px 24px; }
QLineEdit, QTextEdit { background:#081522; color:#f2f7ff; border:1px solid #24445e; border-radius:10px; padding:12px; font-size:16px; }
QScrollArea { background:transparent; }
"""

def main():
    init_db()
    app = QApplication(sys.argv)
    app.setApplicationName("VYRA")
    window = Dashboard()
    # On the Pi, use fullscreen by default; press Esc to exit for maintenance.
    window.showFullScreen()
    window.keyPressEvent = lambda event: window.showNormal() if event.key() == Qt.Key_Escape else QMainWindow.keyPressEvent(window, event)
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()
