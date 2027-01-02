"""
fox_squirrel.desk_window
========================

Purpose
-------
The desk face of Fox Squirrel: one window in which the operator pastes his
playlists, picks a folder, presses one button, chooses what to keep in the
thumbnail grid when it opens, and watches it work; and, unfolded, every
option the program has.

Design
------
**Two faces, three looks** (the operator's design of 30 December 2026).  The
window always opens on its *simple face*: playlists, folder, and one button,
"Make it happen", with Cancel, a progress bar and one live status line.  It
wears the *light* look on a fresh install; a "Dark mode" switch changes the
whole colour scheme and the icon to *dark*, and is remembered.  "More
options" unfolds the *expanded face*: a button to load a roster file, every
option, Update yt-dlp, and the log.  Unfolding puts on the *developer* look
and its icon automatically, like an evolution, and folding returns to light
or dark as the switch says; while unfolded the switch is greyed, since the
developer look overrides it.  The window always opens folded, so the
straightforward face is the one first met.  See ``desk_colour_schemes``.

**The options** expose what an operator plausibly changes between runs and
nothing else: the container (mkv or mp4), video or audio, whether to choose in
the grid (on by default, and on in the simple face, which is the point of
this release), how many downloads at once, signing in, and the sound-alike
survey.  Everything else stays in ``harvest_settings``.  Folding the window
hides the options but keeps their values.

**The log** fills whether or not it is shown, so unfolding after a run shows
everything that happened; the end of a run also says what happened in a
message box, and the report in the folder holds every detail.

**Threads.**  Tk is not thread-safe.  The run happens on a worker thread; every
callback it makes (``log``, ``status``, ``progress``) is marshalled onto the
Tk thread with ``root.after(0, ...)``.  The grid is opened on the Tk thread
by ``curation_grid.TkChooser``, which the worker calls and waits upon.

**Memory between sessions.**  The playlists text, folder and options are saved
to a small JSON file in the per-user configuration directory
(``%APPDATA%\\FoxSquirrel`` on Windows, ``$XDG_CONFIG_HOME/fox-squirrel``
elsewhere) when a run starts and when the window closes, so that the next
session opens where this one left off.  Nothing is saved in the video folder.

**The icon.**  ``main`` claims a Windows taskbar identity before the first
window opens; each change of look sets that look's icon on the window and on
every window opened later, the grid included, and the grid wears the look's
colours too.  See ``window_icon_artwork``.

**Scroll bars.**  Both text boxes (the playlists and the log) wear a themed
scroll bar a quarter larger than the theme's own, in place of the classic
one ``ScrolledText`` supplies (the operator's request of 2 January 2027;
see ``desk_colour_schemes.use_themed_scrollbar``).

**Closing mid-run** asks first, then sets the cancel flag and waits briefly
for the worker to settle, so that the ledger and report are written.

Sources
-------
  * Tkinter documentation: widgets must be touched only from the thread that
    created the interpreter; ``after`` schedules work onto it.
  * Club Ripper v6 ``PlaylistDownloaderApp`` (12 July 2026), from which the
    window's flow descends.
"""

from __future__ import annotations

import json
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import APP_NAME, APP_VERSION
from .desk_colour_schemes import (apply_scheme, colour_text_box, scheme_for,
                                  use_themed_scrollbar)
from .harvest_settings import HarvestSettings
from .playlist_roster import EXAMPLE_ROSTER, parse_roster, read_roster_file
from .window_icon_artwork import apply_window_icon, claim_taskbar_identity

#: Choices offered under "Signing in".
_SIGN_IN_CHOICES = ("No sign-in", "librewolf", "firefox", "brave", "chrome", "edge",
                    "cookies.txt file")

#: The one button of the simple face, in the operator's own words.
_START_LABEL = "Make it happen"

#: Window sizes for the simple and the expanded face.
_SIMPLE_SIZE = "620x460"
_EXPANDED_SIZE = "780x820"


def _config_path() -> str:
    """Where the window remembers its fields between sessions."""
    if os.name == "nt" and os.environ.get("APPDATA"):
        base = os.path.join(os.environ["APPDATA"], "FoxSquirrel")
    else:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME")
                            or os.path.join(os.path.expanduser("~"), ".config"), "fox-squirrel")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "desk-window.json")


class DeskWindow:
    """The main window."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title(f"{APP_NAME} {APP_VERSION}")
        root.minsize(560, 420)
        self.cancel_flag = threading.Event()
        self.worker: threading.Thread | None = None

        self.folder = tk.StringVar()
        self.container = tk.StringVar(value="mkv")
        self.mode = tk.StringVar(value="video-max")
        self.choose = tk.BooleanVar(value=True)
        self.workers = tk.IntVar(value=2)
        self.sign_in = tk.StringVar(value=_SIGN_IN_CHOICES[0])
        self.sign_in_path = tk.StringVar()
        self.survey = tk.BooleanVar(value=False)
        self.status_text = tk.StringVar(value="Idle.")
        self.dark = tk.BooleanVar(value=False)   # a fresh install opens light
        self.expanded = False                    # and always opens simple
        self.scheme = scheme_for(False, False)

        from .curation_grid import TkChooser   # Tk thread, once, before any run
        self.chooser = TkChooser(root, colours_source=lambda: self.scheme.grid)
        self._build()
        self._load_memory()
        self._show_expanded()
        self._apply_look()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- layout --------------------------------------------------------------

    def _build(self) -> None:
        """Lay out every widget on one grid; the expanded-only rows are
        built now and shown or hidden by ``_show_expanded``."""
        frame = ttk.Frame(self.root, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        self.frame = frame

        # Row 0: the switches that change the look.
        head = ttk.Frame(frame)
        head.grid(row=0, column=0, sticky="we", pady=(0, 8))
        ttk.Label(head, text=APP_NAME, style="Heading.TLabel",
                  font=("Segoe UI", 13, "bold")).pack(side="left")
        self.more_button = ttk.Button(head, command=self._toggle_expanded)
        self.more_button.pack(side="right")
        self.dark_check = ttk.Checkbutton(head, text="Dark mode", variable=self.dark,
                                          command=self._apply_look)
        self.dark_check.pack(side="right", padx=(0, 12))

        # Rows 1-2: playlists.
        label_row = ttk.Frame(frame)
        label_row.grid(row=1, column=0, sticky="we")
        ttk.Label(label_row, text="Playlists (one link per line)",
                  font=("Segoe UI", 10, "bold")).pack(side="left")
        self.roster_button = ttk.Button(label_row, text="Load roster file...",
                                        command=self._load_roster)
        self.urls = scrolledtext.ScrolledText(frame, height=6, font=("Consolas", 9), undo=True)
        use_themed_scrollbar(self.urls)    # the larger, themed bar
        self.urls.grid(row=2, column=0, sticky="nsew", pady=(4, 10))

        # Rows 3-4: folder.
        ttk.Label(frame, text="Save videos into", font=("Segoe UI", 10, "bold")).grid(
            row=3, column=0, sticky="w")
        row = ttk.Frame(frame)
        row.grid(row=4, column=0, sticky="we", pady=(4, 10))
        ttk.Entry(row, textvariable=self.folder).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse...", command=self._pick_folder).pack(side="right", padx=(8, 0))

        # Row 5 (expanded only): every option.
        options = ttk.LabelFrame(frame, text="All options", padding=8)
        self.options_frame = options
        ttk.Checkbutton(options, text="Let me choose what to download (thumbnail grid)",
                        variable=self.choose).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(options, text="Video file:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Radiobutton(options, text="mkv (best quality, any codec)", value="mkv",
                        variable=self.container).grid(row=1, column=1, sticky="w", pady=(6, 0))
        ttk.Radiobutton(options, text="mp4 (for picky DJ software)", value="mp4",
                        variable=self.container).grid(row=1, column=2, sticky="w", pady=(6, 0))
        ttk.Label(options, text="Get:").grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(options, text="Video (default)", value="video-max",
                        variable=self.mode).grid(row=2, column=1, sticky="w")
        ttk.Radiobutton(options, text="Audio only (mp3)", value="audio-mp3",
                        variable=self.mode).grid(row=2, column=2, sticky="w")
        ttk.Label(options, text="Downloads at once:").grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Spinbox(options, from_=1, to=4, width=4, textvariable=self.workers).grid(
            row=3, column=1, sticky="w", pady=(6, 0))
        ttk.Label(options, text="Signing in:").grid(row=4, column=0, sticky="w", pady=(6, 0))
        ttk.Combobox(options, values=_SIGN_IN_CHOICES, textvariable=self.sign_in, width=18,
                     state="readonly").grid(row=4, column=1, sticky="w", pady=(6, 0))
        ttk.Entry(options, textvariable=self.sign_in_path, width=34).grid(
            row=4, column=2, sticky="we", pady=(6, 0))
        ttk.Button(options, text="...", width=3, command=self._pick_sign_in_path).grid(
            row=4, column=3, sticky="w", pady=(6, 0))
        ttk.Label(options, text="(profile folder or cookies.txt; blank finds LibreWolf's)",
                  style="Muted.TLabel").grid(row=5, column=1, columnspan=3, sticky="w")
        ttk.Checkbutton(options, text="Afterwards, list probable duplicate recordings "
                        "(needs fpcalc; never deletes)", variable=self.survey).grid(
            row=6, column=0, columnspan=4, sticky="w", pady=(6, 0))
        options.columnconfigure(2, weight=1)

        # Row 6: the buttons.  Make it happen and Cancel are always there.
        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, sticky="we", pady=(0, 8))
        self.start_button = ttk.Button(buttons, text=_START_LABEL, style="Accent.TButton",
                                       command=self._start)
        self.start_button.pack(side="left", fill="x", expand=True)
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self._cancel, state="disabled")
        self.cancel_button.pack(side="left", padx=8)
        self.update_button = ttk.Button(buttons, text="Update yt-dlp", command=self._update_engine)

        # Rows 7-8: progress and one live line.
        self.progress = ttk.Progressbar(frame, mode="determinate")
        self.progress.grid(row=7, column=0, sticky="we")
        ttk.Label(frame, textvariable=self.status_text, font=("Consolas", 9)).grid(
            row=8, column=0, sticky="we", pady=(4, 6))

        # Row 9 (expanded only): the log.  It fills whether shown or not, so
        # expanding after a run shows everything that happened.
        self.log_box = scrolledtext.ScrolledText(frame, height=14, state="disabled",
                                                 font=("Consolas", 9))
        use_themed_scrollbar(self.log_box)

    # -- the three looks --------------------------------------------------

    def _toggle_expanded(self) -> None:
        self.expanded = not self.expanded
        self._show_expanded()
        self._apply_look()

    def _show_expanded(self) -> None:
        """Show or hide the expanded-only rows and resize the window."""
        f = self.frame
        if self.expanded:
            self.roster_button.pack(side="right")
            self.options_frame.grid(row=5, column=0, sticky="we", pady=(0, 10))
            self.update_button.pack(side="left")
            self.log_box.grid(row=9, column=0, sticky="nsew")
            f.rowconfigure(2, weight=0)
            f.rowconfigure(9, weight=1)
            self.more_button.configure(text="Fewer options \u25b4")
            self.root.geometry(_EXPANDED_SIZE)
        else:
            self.roster_button.pack_forget()
            self.options_frame.grid_remove()
            self.update_button.pack_forget()
            self.log_box.grid_remove()
            f.rowconfigure(9, weight=0)
            f.rowconfigure(2, weight=1)
            self.more_button.configure(text="More options \u25be")
            self.root.geometry(_SIMPLE_SIZE)

    def _apply_look(self) -> None:
        """Put on the look for the window's state, with its icon.

        Expanded wears the developer look whatever the dark switch says; the
        switch is greyed while expanded, and its setting returns on folding.
        """
        self.scheme = scheme_for(self.dark.get(), self.expanded)
        apply_scheme(self.root, self.scheme)
        for box in (self.urls, self.log_box):
            colour_text_box(box, self.scheme)
        apply_window_icon(self.root, self.scheme.icon_mode)
        self.dark_check.configure(state="disabled" if self.expanded else "normal")

    # -- thread-safe callbacks (called from the worker) ---------------------

    def _log(self, line: str) -> None:
        def append() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(0, append)

    def _status(self, line: str) -> None:
        self.root.after(0, lambda: self.status_text.set(line))

    def _progress(self, done: int, total: int) -> None:
        def update() -> None:
            self.progress.configure(maximum=max(total, 1))
            self.progress["value"] = done
        self.root.after(0, update)

    # -- actions ---------------------------------------------------------------

    def _pick_folder(self) -> None:
        chosen = filedialog.askdirectory()
        if chosen:
            self.folder.set(chosen)

    def _pick_sign_in_path(self) -> None:
        if self.sign_in.get() == "cookies.txt file":
            chosen = filedialog.askopenfilename(filetypes=[("cookies", "*.txt"), ("all", "*")])
        else:
            chosen = filedialog.askdirectory(title="Browser profile folder")
        if chosen:
            self.sign_in_path.set(chosen)

    def _load_roster(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("roster", "*.txt"), ("all", "*")])
        if not path:
            return
        roster = read_roster_file(path)
        if roster.complaints:
            messagebox.showwarning(APP_NAME, "\n".join(roster.complaints[:12]))
        self.urls.delete("1.0", "end")
        self.urls.insert("1.0", "\n".join(f"{label} | {url}" for label, url in roster.entries))

    def _settings(self) -> HarvestSettings | None:
        """Gather and validate the fields; None (after saying why) if unusable."""
        roster = parse_roster(self.urls.get("1.0", "end"), origin="playlists box")
        if roster.complaints:
            messagebox.showwarning(APP_NAME, "\n".join(roster.complaints[:12]))
        if not roster.entries:
            messagebox.showerror(APP_NAME, "Paste at least one playlist URL.")
            return None
        folder = self.folder.get().strip()
        if not folder:
            messagebox.showerror(APP_NAME, "Choose a folder to save the videos into.")
            return None
        choice = self.sign_in.get()
        path = self.sign_in_path.get().strip() or None
        return HarvestSettings(
            destination=folder, sources=tuple(roster.entries), mode=self.mode.get(),
            video_container=self.container.get(), workers=max(1, min(4, int(self.workers.get()))),
            cookies_from_browser=None if choice in (_SIGN_IN_CHOICES[0], "cookies.txt file") else choice,
            cookies_profile=path if choice not in (_SIGN_IN_CHOICES[0], "cookies.txt file") else None,
            cookies_file=path if choice == "cookies.txt file" else None,
            survey_after_run=self.survey.get())

    def _set_running(self, running: bool) -> None:
        self.start_button.configure(state="disabled" if running else "normal",
                                    text="Running..." if running else _START_LABEL)
        self.update_button.configure(state="disabled" if running else "normal")
        self.cancel_button.configure(state="normal" if running else "disabled")

    def _start(self) -> None:
        settings = self._settings()
        if settings is None:
            return
        self._save_memory()
        self.cancel_flag.clear()
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self.progress["value"] = 0
        self._set_running(True)
        chooser = self.chooser if self.choose.get() else None
        self.worker = threading.Thread(target=self._work, args=(settings, chooser), daemon=False)
        self.worker.start()

    def _work(self, settings: HarvestSettings, chooser) -> None:
        from .harvest_runner import run_harvest
        result = None
        try:
            result = run_harvest(settings, self._log, self._status, self._progress,
                                 self.cancel_flag, chooser)
        except Exception as exc:  # noqa: BLE001 -- already logged and reported
            self._log(f"UNEXPECTED ERROR: {type(exc).__name__}: {exc}")
        self.root.after(0, lambda: self._finish(result))

    def _finish(self, result) -> None:
        self._set_running(False)
        if result is None:
            messagebox.showerror(APP_NAME, "The run stopped on an unexpected error; see the log.")
        elif result.exit_code == 0:
            messagebox.showinfo(APP_NAME, result.headline)
        elif result.exit_code == 3:
            pass   # cancelled: the log says so
        else:
            messagebox.showwarning(APP_NAME, result.headline + "\n\nThe report in the "
                                   "folder lists every failure and what to do about it.")

    def _cancel(self) -> None:
        self.cancel_flag.set()
        self._log(">>> Cancelling after the current fragment ...")
        self.cancel_button.configure(state="disabled")

    def _update_engine(self) -> None:
        from .environment_preflight import update_engine
        self._set_running(True)
        self.cancel_button.configure(state="disabled")

        def work() -> None:
            ok = update_engine(self._log)
            self.root.after(0, lambda: (self._set_running(False), messagebox.showinfo(
                APP_NAME, "yt-dlp updated.  Close and reopen Fox Squirrel to use it." if ok
                else "The update failed; the log shows pip's own words.")))
        threading.Thread(target=work, daemon=True).start()

    def _on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askokcancel(APP_NAME, "A run is in progress.  Cancel it and quit?"):
                return
            self.cancel_flag.set()
            self.worker.join(timeout=10)
        self._save_memory()
        self.root.destroy()

    # -- memory between sessions ---------------------------------------------

    def _save_memory(self) -> None:
        state = {"playlists": self.urls.get("1.0", "end").rstrip("\n"),
                 "folder": self.folder.get(), "container": self.container.get(),
                 "mode": self.mode.get(), "choose": self.choose.get(),
                 "workers": int(self.workers.get()), "sign_in": self.sign_in.get(),
                 "sign_in_path": self.sign_in_path.get(), "survey": self.survey.get(),
                 "dark": self.dark.get()}
        try:
            with open(_config_path(), "w", encoding="utf-8") as handle:
                json.dump(state, handle, indent=2)
        except OSError:
            pass  # memory is a convenience; its loss is harmless

    def _load_memory(self) -> None:
        try:
            with open(_config_path(), encoding="utf-8") as handle:
                state = json.load(handle)
        except (OSError, ValueError):
            self.urls.insert("1.0", EXAMPLE_ROSTER)
            return
        self.urls.insert("1.0", state.get("playlists", ""))
        self.folder.set(state.get("folder", ""))
        self.container.set(state.get("container", "mkv"))
        self.mode.set(state.get("mode", "video-max"))
        self.choose.set(bool(state.get("choose", True)))
        self.workers.set(int(state.get("workers", 2)))
        if state.get("sign_in") in _SIGN_IN_CHOICES:
            self.sign_in.set(state["sign_in"])
        self.sign_in_path.set(state.get("sign_in_path", ""))
        self.survey.set(bool(state.get("survey", False)))
        self.dark.set(bool(state.get("dark", False)))


def main() -> None:
    """Open the window and run Tk's event loop."""
    claim_taskbar_identity()         # before the first window, or it is ignored
    root = tk.Tk()
    DeskWindow(root)                 # puts on its look and icon itself
    root.mainloop()


if __name__ == "__main__":
    main()
