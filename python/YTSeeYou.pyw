"""YTSeeYou window. Double-click this file to start."""
import ctypes
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import ytseeyou_chrome as chrome
import ytseeyou_core as core

TITLE = "YTSeeYou"
MAX_SCREENS = 30
# Remembers where Tor Browser is. Links are deliberately never saved.
SETTINGS = Path(os.environ["APPDATA"]) / "YTSeeYou" / "tor-path.txt"


class App:
    def __init__(self, root):
        self.root = root
        self.session = core.TorSession()
        self.player = chrome.ChromePlayer()
        self.events = queue.Queue()
        self.cancel = None  # a threading.Event while videos are being opened
        self.closing = False

        scale = root.winfo_fpixels("1i") / 96
        px = lambda n: round(n * scale)
        root.title("YTSeeYou - เปิด YouTube หลายจอ")
        root.geometry(f"{px(600)}x{px(490)}")
        root.minsize(px(560), px(450))
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        ttk.Style().configure(".", font=("Segoe UI", 10))

        main = ttk.Frame(root, padding=px(16))
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)

        ttk.Label(main, text="URL ของวิดีโอ YouTube (บรรทัดละ 1 ลิงก์ เปิดลิงก์ละ 1 จอ)").grid(sticky="w")
        box = ttk.Frame(main)
        box.grid(row=1, sticky="nsew", pady=(px(4), px(10)))
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.links = tk.Text(box, height=5, wrap="none", undo=True, font=("Segoe UI", 10))
        self.links.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(box, command=self.links.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.links.configure(yscrollcommand=scroll.set)
        self.links.bind("<Control-KeyPress>", self.on_control_key)
        self.links.bind("<Button-3>", self.show_menu)
        self.menu = tk.Menu(root, tearoff=False)
        for label, event in (("ตัด", "<<Cut>>"), ("คัดลอก", "<<Copy>>"), ("วาง", "<<Paste>>")):
            self.menu.add_command(label=label, command=lambda e=event: self.links.event_generate(e))

        self.use_tor = tk.BooleanVar(value=False)
        self.separate = tk.BooleanVar(value=True)
        self.autoplay = tk.BooleanVar(value=True)
        self.at_end = tk.StringVar(value=chrome.STOP)
        options = ttk.Frame(main)
        options.grid(row=2, sticky="w")
        self.choices = []
        for r, (title, variable, choices) in enumerate((
            ("เบราว์เซอร์", self.use_tor, (("Chrome", False), ("Tor Browser", True))),
            ("เปิดแบบ", self.separate, (("แยกหน้าต่าง เรียงเต็มจอ", True), ("แท็บในหน้าต่างเดียว", False))),
            ("เริ่มเล่น", self.autoplay, (("เล่นทันที", True), ("กดเล่นเอง", False))),
            ("เมื่อวิดีโอจบ", self.at_end, (("หยุด", chrome.STOP), ("วนซ้ำวิดีโอเดิม", chrome.REPEAT),
                                         ("เล่นลิงก์ถัดไป", chrome.NEXT))),
        )):
            ttk.Label(options, text=title).grid(row=r, column=0, sticky="w", pady=px(3))
            for c, (text, value) in enumerate(choices, 1):
                button = ttk.Radiobutton(options, text=text, variable=variable, value=value,
                                         command=self.show_browser_rows)
                button.grid(row=r, column=c, sticky="w", padx=(px(12), 0))
                self.choices.append(button)

        self.chrome_only = options.grid_slaves(row=2) + options.grid_slaves(row=3)

        self.tor_row = ttk.Frame(main)
        self.tor_row.grid(row=3, sticky="ew", pady=(px(8), 0))
        self.tor_row.columnconfigure(1, weight=1)
        ttk.Label(self.tor_row, text="ตำแหน่ง Tor Browser").grid(row=0, column=0)
        self.tor_path = tk.StringVar(value=load_tor_path())
        ttk.Entry(self.tor_row, textvariable=self.tor_path, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=px(8))
        self.browse = ttk.Button(self.tor_row, text="เลือก...", command=self.on_browse)
        self.browse.grid(row=0, column=2)
        self.show_browser_rows()

        row = ttk.Frame(main)
        row.grid(row=4, sticky="w", pady=(px(14), px(8)))
        self.open = ttk.Button(row, text="เปิดวิดีโอ", command=self.on_open, padding=(px(16), px(4)))
        self.open.pack(side="left")
        self.stop = ttk.Button(row, text="ยกเลิก", command=self.on_cancel, padding=(px(8), px(4)), state="disabled")
        self.stop.pack(side="left", padx=px(8))

        self.status = tk.StringVar(value="พร้อมใช้งาน")
        ttk.Label(main, textvariable=self.status, wraplength=px(520)).grid(row=5, sticky="w")
        self.links.focus_set()

    def show_browser_rows(self):
        tor = self.use_tor.get()
        for widgets, visible in (((self.tor_row,), tor), (self.chrome_only, not tor)):
            for widget in widgets:
                widget.grid() if visible else widget.grid_remove()

    def on_control_key(self, event):
        """Tk ties Ctrl+V and friends to Latin letters, so they do nothing with a Thai keyboard layout."""
        if event.keysym.isascii() and len(event.keysym) == 1:
            return None  # Tk handles it
        action = {65: "<<SelectAll>>", 67: "<<Copy>>", 86: "<<Paste>>", 88: "<<Cut>>", 90: "<<Undo>>"}.get(event.keycode)
        if action is None:
            return None
        self.links.event_generate(action)
        return "break"

    def show_menu(self, event):
        if self.cancel is None:
            self.links.focus_set()
            self.menu.tk_popup(event.x_root, event.y_root)

    def on_browse(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="เลือกไฟล์ firefox.exe ในโฟลเดอร์ Tor Browser\\Browser",
            filetypes=[("Tor Browser (firefox.exe)", "firefox.exe")])
        if not path:
            return
        path = os.path.normpath(path)
        if not core.is_tor_browser(path):
            self.show_error("ไฟล์นี้ไม่ใช่ของ Tor Browser กรุณาเลือก firefox.exe ในโฟลเดอร์ Tor Browser\\Browser")
            return
        self.tor_path.set(path)
        self.status.set("พร้อมใช้งาน")
        save_tor_path(path)

    def on_open(self):
        exe = self.tor_path.get()
        separate = self.separate.get()
        try:
            urls = core.parse_links(self.links.get("1.0", "end"))
            if len(urls) > MAX_SCREENS:
                raise core.UserError(f"เปิดได้ครั้งละไม่เกิน {MAX_SCREENS} วิดีโอ")
            if not self.use_tor.get():
                self.player.open_muted(urls, separate, self.at_end.get(), self.autoplay.get())
                # Chrome pauses muted videos that started by themselves while their tab is not showing.
                playing = ("กดเล่นในแต่ละจอ" if not self.autoplay.get() else
                           "เล่นทันที" if separate else "เล่นเฉพาะแท็บที่เปิดดูอยู่")
                self.status.set(f"เปิดแล้ว {len(urls)} วิดีโอใน Chrome (ปิดเสียงไว้) - {playing}\n"
                                "กดปุ่มลำโพงในวิดีโอเพื่อเปิดเสียง")
                return
            if not core.is_tor_browser(exe):
                raise core.UserError('ไม่พบ Tor Browser กรุณากด "เลือก..." เพื่อระบุตำแหน่ง')
        except core.UserError as e:
            self.show_error(str(e))
            return
        self.cancel = threading.Event()
        self.set_busy(True)
        threading.Thread(target=self.work, args=(exe, urls, self.cancel, separate),
                         daemon=True).start()
        self.poll()

    def work(self, exe, urls, cancel, separate_windows):
        """Runs in a worker thread, so it may only talk to the window through the queue."""
        error = None
        try:
            self.session.open_muted(exe, urls, lambda text: self.events.put(("status", text)), cancel,
                                    separate_windows)
            result = f"เปิดแล้ว {len(urls)} วิดีโอ (ปิดเสียงไว้) - คลิกไอคอนลำโพงบนแท็บเพื่อเปิดเสียง"
        except core.Cancelled:
            result = "ยกเลิกแล้ว"
        except core.UserError as e:
            result, error = "เปิดไม่สำเร็จ", str(e)
        except Exception as e:
            result, error = "เปิดไม่สำเร็จ", f"เกิดข้อผิดพลาด: {e!r}"
        self.events.put(("done", (result, error)))

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get()
            if kind == "status":
                if not self.cancel.is_set():
                    self.status.set(value)
                continue
            self.cancel = None
            if self.closing:
                self.shut_down()
                return
            result, error = value
            self.set_busy(False)
            self.status.set(result)
            if error:
                self.show_error(error)
            return
        self.root.after(100, self.poll)

    def on_cancel(self):
        self.stop.configure(state="disabled")
        self.status.set("กำลังยกเลิก ...")
        self.cancel.set()

    def on_close(self):
        if self.cancel is None:
            self.shut_down()
        elif not self.closing:
            # Let the worker stop first; poll() closes the window afterwards.
            self.closing = True
            self.on_cancel()

    def shut_down(self):
        self.root.withdraw()
        self.root.update_idletasks()
        if not self.session.close():
            self.show_error("ปิดการเชื่อมต่อกับ Tor Browser ไม่สำเร็จ\nกรุณาปิด Tor Browser เมื่อดูเสร็จ เพื่อความปลอดภัย")
        self.root.destroy()

    def set_busy(self, busy):
        for widget in (self.links, *self.choices, self.browse, self.open):
            widget.configure(state="disabled" if busy else "normal")
        self.stop.configure(state="normal" if busy else "disabled")

    def show_error(self, message):
        messagebox.showwarning(TITLE, message, parent=self.root)


def load_tor_path():
    try:
        saved = SETTINGS.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        saved = ""
    return saved if core.is_tor_browser(saved) else core.find_tor_browser()


def save_tor_path(path):
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(path, encoding="utf-8")
    except OSError:
        pass  # Not essential: the user can pick the file again next time.


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    # Two copies would fight over the same Tor Browser control port. Windows frees this on exit.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mutex = kernel32.CreateMutexW(None, False, "Local\\YTSeeYou")
    already_exists = 183
    if mutex and ctypes.get_last_error() == already_exists:
        root.withdraw()
        messagebox.showinfo(TITLE, "โปรแกรม YTSeeYou เปิดอยู่แล้ว")
        return
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
