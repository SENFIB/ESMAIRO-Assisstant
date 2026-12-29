"""ESMAIRO Windows desktop front end (Tkinter + shared offline core)."""
from __future__ import annotations

import json
import os
import queue
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import filedialog, simpledialog, messagebox

from esmairo_core.persian_model import MODEL_ID
from esmairo_core.windows_platform import WindowsAssistant


def default_store_dir() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "ESMAIRO"
    return Path.home() / ".esmairo"


def bundled_model_path() -> Path | None:
    configured = os.environ.get("ESMAIRO_PERSIAN_MODEL")
    if configured:
        path = Path(configured)
        return path if path.is_dir() else None
    if getattr(sys, "frozen", False):
        path = Path(getattr(sys, "_MEIPASS", "")) / "model" / MODEL_ID
        return path if path.is_dir() else None
    path = Path(__file__).parent / "model" / MODEL_ID
    return path if path.is_dir() else None


class EsmairoWindow(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ESMAIRO")
        self.geometry("760x620")
        self.store_dir = Path(os.environ.get("ESMAIRO_STORE_DIR", str(default_store_dir())))
        self.model_path = bundled_model_path()
        self.assistant = None
        self.session_id = None
        self.initialization_error = None
        self.events = queue.Queue()
        self._build_ui()
        self._initialize()
        self.after(100, self._drain_events)

    def _build_ui(self):
        container = tk.Frame(self, padx=16, pady=16)
        container.pack(fill="both", expand=True)
        tk.Label(container, text="ESMAIRO", font=("Segoe UI", 22, "bold")).pack(anchor="w")
        tk.Label(container, text="دستیار شخصی آفلاین و تأییدشده صاحب دستگاه",
                 font=("Segoe UI", 11)).pack(anchor="w", pady=(0, 12))
        self.status = tk.Text(container, height=12, wrap="word", state="disabled")
        self.status.pack(fill="both", expand=True)
        buttons = tk.Frame(container)
        buttons.pack(fill="x", pady=10)
        tk.Button(buttons, text="ثبت صدای صاحب دستگاه", command=self.enroll).pack(side="left", padx=4)
        tk.Button(buttons, text="ضبط و فعال‌سازی «اسمایرو»", command=self.record).pack(side="left", padx=4)
        self.command = tk.Entry(container, font=("Segoe UI", 12))
        self.command.pack(fill="x", pady=(4, 8))
        tk.Button(container, text="اجرای فرمان در نشست تأییدشده", command=self.execute).pack(anchor="w")

    def _initialize(self):
        try:
            self.assistant = WindowsAssistant.create(self.store_dir, self.model_path)
            self._show(self.assistant.status())
        except Exception as exc:
            self.initialization_error = str(exc)
            self._show({"product": "ESMAIRO", "owner_enrolled": False, "error": self.initialization_error})

    def _post(self, callback):
        self.events.put(callback)

    def _drain_events(self):
        while True:
            try:
                callback = self.events.get_nowait()
            except queue.Empty:
                break
            callback()
        self.after(100, self._drain_events)

    def _show(self, value):
        self.status.configure(state="normal")
        self.status.delete("1.0", "end")
        self.status.insert("1.0", json.dumps(value, ensure_ascii=False, default=str, indent=2))
        self.status.configure(state="disabled")

    def _error(self, exc):
        self._show({"error": f"{type(exc).__name__}: {exc}"})

    def enroll(self):
        owner_id = simpledialog.askstring("ESMAIRO", "شناسه صاحب دستگاه:", parent=self)
        if not owner_id:
            return
        owner = filedialog.askopenfilenames(parent=self, title="چند نمونه متنوع صدای صاحب دستگاه",
                                            filetypes=[("WAV", "*.wav")])
        negative = filedialog.askopenfilenames(parent=self, title="نمونه صدای فرد دیگر / پس‌زمینه",
                                               filetypes=[("WAV", "*.wav")])
        if not owner or not negative:
            messagebox.showinfo("ESMAIRO", "نمونه‌های صاحب و فرد دیگر هر دو لازم هستند.")
            return
        background = filedialog.askopenfilenames(parent=self, title="نمونه‌های پس‌زمینه اختیاری",
                                                 filetypes=[("WAV", "*.wav")])
        try:
            result = WindowsAssistant.enroll_files(
                self.store_dir, owner_id, list(owner), list(negative), list(background))
            self.assistant = WindowsAssistant.create(self.store_dir, self.model_path)
            self.session_id = None
            self._show({"enrollment": result, "status": self.assistant.status()})
        except Exception as exc:
            self._error(exc)

    def record(self):
        if self.assistant is None:
            self._show({"error": self.initialization_error or "owner enrollment is required"})
            return
        def work():
            try:
                import sounddevice as sd
                audio = sd.rec(6 * 16000, samplerate=16000, channels=1, dtype="int16")
                result = self.assistant.process_audio(audio.tobytes(), 16000)
                self._post(lambda result=result: self._audio_done(result))
            except Exception as exc:
                self._post(lambda exc=exc: self._error(exc))
        threading.Thread(target=work, daemon=True).start()

    def _audio_done(self, result):
        # A denied/failed activation invalidates the front end's previous
        # session as well as the core-side session.
        self.session_id = result.get("session_id") or None
        self._show(result)

    def execute(self):
        if not self.session_id:
            self._show({"error": "an owner-verified audio session is required"})
            return
        text = self.command.get()
        session = self.session_id
        def work():
            result = self.assistant.execute_text(text, session)
            self._post(lambda result=result: self._show(result))
        threading.Thread(target=work, daemon=True).start()


def main() -> int:
    app = EsmairoWindow()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
