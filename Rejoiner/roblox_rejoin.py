import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import subprocess
import sys
import os
import psutil
import re
from datetime import datetime

try:
    import win32gui
    import win32con
    import win32process
    WIN32_AVAILABLE = True
except ImportError:
    WIN32_AVAILABLE = False

# ── Constants ────────────────────────────────────────────────────────────────
POLL_INTERVAL   = 3          # seconds between process checks
REJOIN_DELAY    = 60         # seconds to wait before rejoining
ROBLOX_EXE      = "RobloxPlayerBeta.exe"

# ── Helpers ──────────────────────────────────────────────────────────────────
def is_roblox_running() -> bool:
    for proc in psutil.process_iter(["name"]):
        try:
            if proc.info["name"] and ROBLOX_EXE.lower() in proc.info["name"].lower():
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False

def get_roblox_pid() -> int | None:
    for proc in psutil.process_iter(["name", "pid"]):
        try:
            if proc.info["name"] and ROBLOX_EXE.lower() in proc.info["name"].lower():
                return proc.info["pid"]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return None

def extract_place_id(url: str) -> str | None:
    """Extract Roblox place/game ID from a URL."""
    patterns = [
        r"roblox\.com/games/(\d+)",
        r"roblox\.com/share\?.*placeId=(\d+)",
    ]
    for pattern in patterns:
        m = re.search(pattern, url)
        if m:
            return m.group(1)
    # bare number
    if url.strip().isdigit():
        return url.strip()
    return None

# ── Main App ──────────────────────────────────────────────────────────────────
class RobloxMonitorApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Roblox Auto-Rejoin")
        self.resizable(False, False)
        self.configure(bg="#1a1a2e")

        # State
        self.monitoring        = False
        self.monitor_thread    = None
        self.log_entries       = []
        self.rejoin_url        = tk.StringVar()
        self.status_var        = tk.StringVar(value="Idle")
        self.roblox_was_open   = False
        self.countdown_active  = False
        self.autokill_active   = False
        self.autokill_thread   = None

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── UI ────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        PAD = 14
        BG  = "#1a1a2e"
        CARD = "#16213e"
        ACC  = "#e94560"
        FG   = "#eaeaea"
        DIM  = "#8892a4"
        MONO = ("Consolas", 9)
        SANS = ("Segoe UI", 10)

        # ── Title bar ──────────────────────────────────────────────────────
        title_frame = tk.Frame(self, bg=ACC, pady=8)
        title_frame.pack(fill="x")
        tk.Label(title_frame, text="🎮  ROBLOX AUTO-REJOIN", font=("Segoe UI", 13, "bold"),
                 bg=ACC, fg="white").pack()

        # ── URL input ──────────────────────────────────────────────────────
        url_card = tk.Frame(self, bg=CARD, padx=PAD, pady=PAD, bd=0)
        url_card.pack(fill="x", padx=PAD, pady=(PAD, 4))

        tk.Label(url_card, text="Game URL or Place ID", font=("Segoe UI", 9, "bold"),
                 bg=CARD, fg=DIM).pack(anchor="w")
        tk.Label(url_card,
                 text="e.g.  https://www.roblox.com/games/480700693  or just  480700693",
                 font=("Segoe UI", 8), bg=CARD, fg="#556070").pack(anchor="w")

        entry_row = tk.Frame(url_card, bg=CARD)
        entry_row.pack(fill="x", pady=(6, 0))

        self.url_entry = tk.Entry(entry_row, textvariable=self.rejoin_url,
                                  font=SANS, bg="#0f3460", fg=FG,
                                  insertbackground=FG, relief="flat",
                                  bd=0, highlightthickness=1,
                                  highlightcolor=ACC, highlightbackground="#2a3a5a")
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=6, ipadx=6)

        tk.Button(entry_row, text="Paste", font=("Segoe UI", 8),
                  bg="#0f3460", fg=DIM, relief="flat", cursor="hand2",
                  activebackground="#1a4a80", activeforeground=FG,
                  command=self._paste_url).pack(side="left", padx=(6, 0), ipady=6, ipadx=8)

        # ── Status panel ──────────────────────────────────────────────────
        status_card = tk.Frame(self, bg=CARD, padx=PAD, pady=10)
        status_card.pack(fill="x", padx=PAD, pady=4)

        row = tk.Frame(status_card, bg=CARD)
        row.pack(fill="x")

        tk.Label(row, text="Status:", font=("Segoe UI", 9, "bold"),
                 bg=CARD, fg=DIM).pack(side="left")
        self.status_label = tk.Label(row, textvariable=self.status_var,
                                     font=("Segoe UI", 9, "bold"),
                                     bg=CARD, fg="#4ade80")
        self.status_label.pack(side="left", padx=(6, 0))

        self.roblox_indicator = tk.Label(row, text="● Roblox: checking…",
                                         font=("Segoe UI", 8), bg=CARD, fg=DIM)
        self.roblox_indicator.pack(side="right")

        # Countdown bar
        self.countdown_frame = tk.Frame(status_card, bg=CARD)
        self.countdown_frame.pack(fill="x", pady=(8, 0))

        self.countdown_label = tk.Label(self.countdown_frame, text="",
                                        font=("Segoe UI", 8), bg=CARD, fg=DIM)
        self.countdown_label.pack(anchor="w")

        self.progress = ttk.Progressbar(self.countdown_frame, mode="determinate",
                                        maximum=REJOIN_DELAY, length=350)
        style = ttk.Style(self)
        style.theme_use("default")
        style.configure("red.Horizontal.TProgressbar",
                        troughcolor=BG, background=ACC, thickness=6)
        self.progress.configure(style="red.Horizontal.TProgressbar")

        # ── Buttons ───────────────────────────────────────────────────────
        btn_frame = tk.Frame(self, bg=BG, padx=PAD, pady=8)
        btn_frame.pack(fill="x")

        self.start_btn = tk.Button(btn_frame, text="▶  Start Monitoring",
                                   font=("Segoe UI", 10, "bold"),
                                   bg=ACC, fg="white", relief="flat",
                                   activebackground="#c73652", activeforeground="white",
                                   cursor="hand2", pady=8,
                                   command=self._toggle_monitor)
        self.start_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        tk.Button(btn_frame, text="Test Rejoin",
                  font=("Segoe UI", 10),
                  bg="#0f3460", fg=FG, relief="flat",
                  activebackground="#1a4a80", activeforeground=FG,
                  cursor="hand2", pady=8,
                  command=self._test_rejoin).pack(side="left", ipadx=10, padx=(0, 6))

        self.autokill_btn = tk.Button(btn_frame, text="💀  Auto-Kill: OFF",
                  font=("Segoe UI", 10),
                  bg="#1a1a2e", fg="#8892a4", relief="flat",
                  activebackground="#2a0a0a", activeforeground="#f87171",
                  cursor="hand2", pady=8,
                  command=self._toggle_autokill)
        self.autokill_btn.pack(side="left", ipadx=10)

        # ── Log ──────────────────────────────────────────────────────────
        log_card = tk.Frame(self, bg=CARD, padx=PAD, pady=PAD)
        log_card.pack(fill="both", expand=True, padx=PAD, pady=(0, PAD))

        log_header = tk.Frame(log_card, bg=CARD)
        log_header.pack(fill="x")
        tk.Label(log_header, text="Event Log", font=("Segoe UI", 9, "bold"),
                 bg=CARD, fg=DIM).pack(side="left")
        tk.Button(log_header, text="Clear", font=("Segoe UI", 8),
                  bg=CARD, fg=DIM, relief="flat", cursor="hand2",
                  activebackground=BG, activeforeground=FG,
                  command=self._clear_log).pack(side="right")

        log_frame = tk.Frame(log_card, bg="#0a0f1e")
        log_frame.pack(fill="both", expand=True, pady=(6, 0))

        self.log_text = tk.Text(log_frame, font=MONO, bg="#0a0f1e", fg="#7aefb2",
                                insertbackground=FG, relief="flat", bd=0,
                                height=10, state="disabled",
                                selectbackground="#1a4a80")
        scrollbar = tk.Scrollbar(log_frame, command=self.log_text.yview,
                                 bg=BG, troughcolor=CARD, width=10)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True, padx=4, pady=4)

        # Tag colours for log
        self.log_text.tag_configure("info",    foreground="#7aefb2")
        self.log_text.tag_configure("warn",    foreground="#facc15")
        self.log_text.tag_configure("error",   foreground="#f87171")
        self.log_text.tag_configure("action",  foreground="#60a5fa")
        self.log_text.tag_configure("dim",     foreground="#556070")

        # Footer
        tk.Label(self, text="Waits 60 s after crash · launches Roblox directly · focuses window",
                 font=("Segoe UI", 7), bg=BG, fg="#3a4a5a").pack(pady=(0, 6))

        self._log("Monitor ready. Enter a game URL and click Start.", "dim")
        if not WIN32_AVAILABLE:
            self._log("Warning: pywin32 not installed — window auto-focus disabled.", "warn")
            self._log("Run:  pip install pywin32", "warn")
        self._refresh_roblox_indicator()

    # ── Logging ───────────────────────────────────────────────────────────────
    def _log(self, msg: str, tag: str = "info"):
        ts  = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line, tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    # ── Roblox indicator (runs every 3 s via after) ───────────────────────────
    def _refresh_roblox_indicator(self):
        running = is_roblox_running()
        if running:
            self.roblox_indicator.configure(text="● Roblox: Running", fg="#4ade80")
        else:
            self.roblox_indicator.configure(text="● Roblox: Closed", fg="#f87171")
        self.after(3000, self._refresh_roblox_indicator)

    # ── Controls ──────────────────────────────────────────────────────────────
    def _paste_url(self):
        try:
            clip = self.clipboard_get()
            self.rejoin_url.set(clip.strip())
        except tk.TclError:
            pass

    def _toggle_monitor(self):
        if self.monitoring:
            self._stop_monitor()
        else:
            self._start_monitor()

    def _start_monitor(self):
        url_raw = self.rejoin_url.get().strip()
        if not url_raw:
            messagebox.showwarning("No URL", "Please enter a Roblox game URL or place ID.")
            return

        place_id = extract_place_id(url_raw)
        if not place_id:
            messagebox.showerror("Invalid URL",
                                 "Couldn't find a place ID in what you entered.\n"
                                 "Try: https://www.roblox.com/games/480700693")
            return

        self._log(f"Starting monitor  |  Place ID: {place_id}", "action")
        self._log(f"Roblox currently {'running' if is_roblox_running() else 'closed'} at startup.", "dim")

        self.monitoring     = True
        self.place_id       = place_id
        self.roblox_was_open = is_roblox_running()

        self.start_btn.configure(text="■  Stop Monitoring", bg="#374151")
        self._set_status("Monitoring…", "#4ade80")
        self.url_entry.configure(state="disabled")

        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()

    def _stop_monitor(self):
        self.monitoring = False
        self.start_btn.configure(text="▶  Start Monitoring", bg="#e94560")
        self._set_status("Idle", "#8892a4")
        self.url_entry.configure(state="normal")
        self.countdown_label.configure(text="")
        self.progress.configure(value=0)
        self._log("Monitoring stopped.", "warn")

    # ── Monitor thread ────────────────────────────────────────────────────────
    def _monitor_loop(self):
        """Runs in background thread. Detects close, waits, rejoins."""
        first_check = True

        while self.monitoring:
            running = is_roblox_running()

            if first_check:
                self.roblox_was_open = running
                first_check = False
                time.sleep(POLL_INTERVAL)
                continue

            if self.roblox_was_open and not running:
                # ── Roblox just closed ──────────────────────────────────────
                self._log("Roblox closed detected! Starting 60-second countdown…", "warn")
                self.after(0, lambda: self._set_status("Crash detected – waiting…", "#facc15"))

                # Countdown
                for remaining in range(REJOIN_DELAY, 0, -1):
                    if not self.monitoring:
                        return
                    self.after(0, self._update_countdown, remaining)
                    time.sleep(1)

                if not self.monitoring:
                    return

                self.after(0, self._update_countdown, 0)
                self._log("Countdown done. Launching Roblox…", "action")
                self.after(0, lambda: self._set_status("Rejoining…", "#60a5fa"))
                self._open_game()

                # Wait for Roblox to come back up (up to 90 s)
                for _ in range(30):
                    if not self.monitoring:
                        return
                    if is_roblox_running():
                        self._log("Roblox is running again! Resuming monitor.", "action")
                        self.after(0, lambda: self._set_status("Monitoring…", "#4ade80"))
                        self.roblox_was_open = True
                        break
                    time.sleep(3)
                else:
                    self._log("Roblox didn't restart within 90 s. Still watching…", "warn")
                    self.roblox_was_open = False

            elif not self.roblox_was_open and running:
                self._log("Roblox opened.", "info")
                self.roblox_was_open = True

            else:
                self.roblox_was_open = running

            time.sleep(POLL_INTERVAL)

    def _update_countdown(self, remaining: int):
        if remaining > 0:
            self.countdown_label.configure(
                text=f"Rejoining in {remaining}s…",
                fg="#facc15")
            self.progress.configure(value=REJOIN_DELAY - remaining)
        else:
            self.countdown_label.configure(text="Opening now!", fg="#60a5fa")
            self.progress.configure(value=REJOIN_DELAY)

    # ── Rejoin logic ──────────────────────────────────────────────────────────
    def _open_game(self):
        """Launch Roblox directly via roblox:// URI, then focus the window."""
        place_id   = self.place_id
        launch_url = f"roblox://experiences/start?placeId={place_id}"

        try:
            # Fire the roblox:// URI — Windows opens the Roblox launcher directly,
            # no browser tab involved.
            self._log(f"Launching: {launch_url}", "action")
            subprocess.Popen(
                ["cmd", "/c", "start", "", launch_url],
                shell=False,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
        except Exception as exc:
            self._log(f"Launch failed: {exc}", "error")
            return

        # Wait for the Roblox window to appear, then bring it to the front
        self._log("Waiting for Roblox window…", "dim")
        focused = False
        for _ in range(40):          # up to ~40 s
            time.sleep(1)
            if not self.monitoring:
                return
            hwnd = self._find_roblox_hwnd()
            if hwnd:
                self._focus_window(hwnd)
                self._log("Roblox window focused.", "action")
                focused = True
                break

        if not focused:
            self._log("Couldn't find Roblox window to focus (it may still be loading).", "warn")

    def _find_roblox_hwnd(self):
        """Return the HWND of the first visible Roblox window, or None."""
        if not WIN32_AVAILABLE:
            return None
        found = []

        def _cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            # Roblox main window titles contain "Roblox" or "ROBLOX"
            if "roblox" in title.lower():
                # Filter out our own monitor window
                if "auto-rejoin" not in title.lower():
                    found.append(hwnd)

        win32gui.EnumWindows(_cb, None)
        return found[0] if found else None

    def _focus_window(self, hwnd):
        """Bring a window to the foreground."""
        if not WIN32_AVAILABLE or not hwnd:
            return
        try:
            # Restore if minimised
            placement = win32gui.GetWindowPlacement(hwnd)
            if placement[1] == win32con.SW_SHOWMINIMIZED:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            win32gui.BringWindowToTop(hwnd)
        except Exception as exc:
            self._log(f"Focus error: {exc}", "warn")

    # ── Auto-Kill ─────────────────────────────────────────────────────────────
    AUTOKILL_INTERVAL = 20 * 60   # 20 minutes in seconds

    def _toggle_autokill(self):
        if self.autokill_active:
            self.autokill_active = False
            self.autokill_btn.configure(text="💀  Auto-Kill: OFF", bg="#1a1a2e", fg="#8892a4")
            self._log("Auto-Kill disabled.", "warn")
        else:
            if not is_roblox_running():
                messagebox.showwarning("Roblox not running",
                                       "Start Roblox first, then enable Auto-Kill.")
                return
            self.autokill_active = True
            self.autokill_btn.configure(text="💀  Auto-Kill: ON", bg="#4a0a0a", fg="#f87171")
            self._log("Auto-Kill enabled — will kill Roblox every 20 minutes.", "warn")
            self.autokill_thread = threading.Thread(target=self._autokill_loop, daemon=True)
            self.autokill_thread.start()

    def _autokill_loop(self):
        """Background thread: kills Roblox every 20 minutes."""
        TICK = 1   # resolution in seconds
        elapsed = 0
        while self.autokill_active:
            time.sleep(TICK)
            elapsed += TICK
            remaining = self.AUTOKILL_INTERVAL - elapsed
            # Update button label with countdown every second
            mins, secs = divmod(remaining, 60)
            label = f"💀  Kill in {int(mins):02d}:{int(secs):02d}"
            self.after(0, self.autokill_btn.configure, {"text": label})

            if elapsed >= self.AUTOKILL_INTERVAL:
                elapsed = 0
                self._log("Auto-Kill: killing RobloxPlayerBeta.exe…", "warn")
                self._kill_roblox()

    def _kill_roblox(self):
        """Terminate all RobloxPlayerBeta.exe processes."""
        killed = 0
        for proc in psutil.process_iter(["name", "pid"]):
            try:
                if proc.info["name"] and ROBLOX_EXE.lower() in proc.info["name"].lower():
                    proc.kill()
                    killed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if killed:
            self._log(f"Auto-Kill: terminated {killed} Roblox process(es).", "action")
        else:
            self._log("Auto-Kill: no Roblox process found to kill.", "dim")

    def _test_rejoin(self):
        url_raw = self.rejoin_url.get().strip()
        place_id = extract_place_id(url_raw) if url_raw else None
        if not place_id:
            messagebox.showwarning("No URL", "Enter a valid Roblox URL first.")
            return
        self.place_id = place_id
        self._log("Test: opening game now (no delay)…", "action")
        threading.Thread(target=self._open_game, daemon=True).start()

    # ── Status helper ─────────────────────────────────────────────────────────
    def _set_status(self, text: str, colour: str = "#4ade80"):
        self.status_var.set(text)
        self.status_label.configure(fg=colour)

    # ── Close ─────────────────────────────────────────────────────────────────
    def _on_close(self):
        self.monitoring = False
        self.autokill_active = False
        self.destroy()


if __name__ == "__main__":
    app = RobloxMonitorApp()
    app.mainloop()
