"""Tk popups: dialogs, error box, progress window, toast."""
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from .config import APP_NAME, ICON_FILE, log
from . import config

FONT = ("Nirmala UI", 10)  # Nirmala UI has Bangla glyphs (Windows 8+)
BOLD = ("Nirmala UI", 12, "bold")
BOLD9 = ("Nirmala UI", 10, "bold")


def open_log():
    try:
        os.startfile(config.LOG_FILE)
    except OSError as e:
        log.error("Could not open log: %s", e)


class UI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.q = queue.Queue()
        self.img = None
        try:
            self.root.iconbitmap(default=ICON_FILE)
            self.img = ImageTk.PhotoImage(Image.open(ICON_FILE).convert("RGBA").resize((48, 48), Image.LANCZOS))
        except Exception as e:
            log.warning("Icon load failed: %s", e)
        self.root.after(100, self._poll)

    # --- threading ---
    def call(self, fn, *a, **k):
        self.q.put((fn, a, k))

    def sync(self, fn, *a):
        if threading.current_thread() is threading.main_thread():
            return fn(*a)
        ev, box = threading.Event(), {}

        def w():
            try:
                box["r"] = fn(*a)
            except Exception as e:
                box["e"] = e
            finally:
                ev.set()
        self.call(w)
        ev.wait()
        if "e" in box:
            raise box["e"]
        return box.get("r")

    def _poll(self):
        try:
            while True:
                fn, a, k = self.q.get_nowait()
                try:
                    fn(*a, **k)
                except Exception:
                    log.exception("UI error")
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def run(self):
        self.root.mainloop()

    def quit(self):
        self.call(self.root.quit)

    # --- windows ---
    def window(self, title):
        w = tk.Toplevel(self.root)
        w.title(title)
        w.resizable(False, False)
        w.attributes("-topmost", True)
        w.configure(padx=18, pady=16)
        return w

    def center(self, w):
        w.update_idletasks()
        x = (w.winfo_screenwidth() - w.winfo_width()) // 2
        y = (w.winfo_screenheight() - w.winfo_height()) // 3
        w.geometry(f"+{x}+{y}")
        w.lift()
        w.focus_force()

    def dialog(self, title, heading, body, buttons, error=False, on_close=None):
        """buttons: list of (label, callback, closes_window)."""
        w = self.window(title)
        if self.img:
            tk.Label(w, image=self.img).grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 14))
        tk.Label(w, text=heading, font=BOLD, fg="#b00020" if error else "#1f1f1f", justify="left",
                 wraplength=400).grid(row=0, column=1, sticky="w")
        tk.Label(w, text=body, font=FONT, justify="left", wraplength=400).grid(row=1, column=1, sticky="w", pady=(8, 14))
        bf = tk.Frame(w)
        bf.grid(row=2, column=0, columnspan=2, sticky="e")
        for i, (label, cb, closes) in enumerate(buttons):
            def h(cb=cb, closes=closes):
                if closes:
                    w.destroy()
                if cb:
                    cb()
            b = ttk.Button(bf, text=label, command=h)
            b.pack(side="left", padx=4)
            if i == 0:
                b.focus_set()
        w.protocol("WM_DELETE_WINDOW", lambda: (w.destroy(), on_close and on_close()))
        self.center(w)
        return w

    def error(self, reason, next_step, retry=None, url=None):
        import webbrowser
        buttons = [("আবার চেষ্টা", retry, True)] if retry else []
        if url:
            buttons.append(("ওয়েবসাইট খুলুন", lambda: webbrowser.open(url), False))
        buttons += [("লগ দেখুন", open_log, False), ("বন্ধ করুন", None, True)]
        self.dialog(f"{APP_NAME} - সমস্যা", reason, "কী করবেন: " + next_step, buttons, error=True)

    def choose(self, title, heading, items, ok_label, on_ok, multi=False, body=""):
        """List dialog. items: [(label, value, checked)]. on_ok(list_of_values) for multi, on_ok(value) otherwise."""
        w = self.window(title)
        if self.img:
            tk.Label(w, image=self.img).grid(row=0, column=0, rowspan=3, sticky="n", padx=(0, 14))
        tk.Label(w, text=heading, font=BOLD, justify="left", wraplength=460).grid(row=0, column=1, sticky="w")
        if body:
            tk.Label(w, text=body, font=FONT, justify="left", wraplength=460).grid(row=1, column=1, sticky="w", pady=(4, 0))
        box = tk.Frame(w)
        box.grid(row=2, column=1, sticky="w", pady=(10, 14))
        vars_ = []
        single = tk.IntVar(value=0)
        for i, (label, value, checked) in enumerate(items):
            if multi:
                v = tk.BooleanVar(value=checked)
                ttk.Checkbutton(box, text=label, variable=v).pack(anchor="w", pady=1)
                vars_.append((v, value))
            else:
                ttk.Radiobutton(box, text=label, variable=single, value=i).pack(anchor="w", pady=1)

        def ok():
            w.destroy()
            if multi:
                on_ok([val for v, val in vars_ if v.get()])
            else:
                on_ok(items[single.get()][1])
        bf = tk.Frame(w)
        bf.grid(row=3, column=0, columnspan=2, sticky="e")
        ttk.Button(bf, text=ok_label, command=ok).pack(side="left", padx=4)
        ttk.Button(bf, text="বাতিল", command=w.destroy).pack(side="left", padx=4)
        self.center(w)

    def notify(self, title, text, buttons=(), timeout=15000):
        """Small toast in the bottom-right corner. buttons: (label, callback)."""
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        f = tk.Frame(w, bg="white", highlightbackground="#9aa4b1", highlightthickness=1, padx=14, pady=12)
        f.pack(fill="both", expand=True)
        if self.img:
            tk.Label(f, image=self.img, bg="white").grid(row=0, column=0, rowspan=3, sticky="n", padx=(0, 12))
        tk.Label(f, text=title, font=BOLD9, bg="white", anchor="w").grid(row=0, column=1, sticky="w")
        tk.Button(f, text="✕", bd=0, bg="white", command=w.destroy).grid(row=0, column=2, sticky="ne")
        tk.Label(f, text=text, font=FONT, bg="white", justify="left", wraplength=280).grid(row=1, column=1, sticky="w",
                                                                                          pady=(4, 6))
        if buttons:
            bf = tk.Frame(f, bg="white")
            bf.grid(row=2, column=1, sticky="w")
            for label, cb in buttons:
                ttk.Button(bf, text=label, command=lambda cb=cb: (w.destroy(), cb())).pack(side="left", padx=(0, 6))
        w.update_idletasks()
        x = w.winfo_screenwidth() - w.winfo_width() - 16
        y = w.winfo_screenheight() - w.winfo_height() - 64
        w.geometry(f"+{x}+{y}")
        w.after(timeout, lambda: w.winfo_exists() and w.destroy())


class Progress:
    """Progress window with a checklist of steps. Safe to use from worker threads."""

    def __init__(self, ui, title, steps):
        self.ui, self.steps, self.title = ui, steps, title
        ui.sync(self._build)

    def _build(self):
        w = self.w = self.ui.window(self.title)
        w.protocol("WM_DELETE_WINDOW", lambda: None)
        n = len(self.steps)
        if self.ui.img:
            tk.Label(w, image=self.ui.img).grid(row=0, column=0, rowspan=n + 3, sticky="n", padx=(0, 14))
        tk.Label(w, text=self.title, font=BOLD).grid(row=0, column=1, sticky="w", pady=(0, 8))
        self.labels = []
        for i, s in enumerate(self.steps):
            lb = tk.Label(w, text="○  " + s, font=FONT, fg="#777", anchor="w")
            lb.grid(row=i + 1, column=1, sticky="w")
            self.labels.append(lb)
        self.bar = ttk.Progressbar(w, length=380, maximum=n)
        self.bar.grid(row=n + 1, column=1, sticky="w", pady=(10, 4))
        self.status = tk.Label(w, text="", font=FONT, fg="#555", wraplength=380, justify="left", anchor="w")
        self.status.grid(row=n + 2, column=1, sticky="w")
        self.ui.center(w)

    def step(self, i, detail=""):
        self.ui.call(self._step, i, detail)

    def _step(self, i, detail):
        if not self.w.winfo_exists():
            return
        for j, lb in enumerate(self.labels):
            if j < i:
                lb.config(text="✔  " + self.steps[j], fg="#1a7f37", font=FONT)
            elif j == i:
                lb.config(text="➜  " + self.steps[j], fg="#000", font=BOLD9)
        self.bar["value"] = i + 0.5
        self.status.config(text=detail)

    def finish(self):
        def f():
            if self.w.winfo_exists():
                self._step(len(self.steps), "সম্পন্ন।")
                self.bar["value"] = len(self.steps)
                self.w.after(1200, self.w.destroy)
        self.ui.call(f)

    def close(self):
        self.ui.call(lambda: self.w.winfo_exists() and self.w.destroy())
