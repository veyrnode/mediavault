"""MediaVault desktop interface. Workers report through a queue to the Tk thread."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from uuid import uuid4

import customtkinter as ctk
from PIL import Image

from core import (
    DENO_DOWNLOAD, FFMPEG_DOWNLOAD, GITHUB, SOCIAL, VERSION, Cancelled, Job, LocalStore, analyze,
    default_format, download, error_key, fetch_thumbnail, find_ffmpeg, media_tools,
    parse_link, private_folder, resource,
)
from locale_es import STRINGS


BG, SURFACE, ELEVATED, BORDER = "#0B0D14", "#141722", "#1C2030", "#2A2F3D"
ACCENT, TEXT, MUTED = "#7865F2", "#F4F5F7", "#949BAD"
SUCCESS, ERROR = "#34D399", "#F87171"
PAGES = ("Download", "Queue", "Library", "Settings", "About")
ICONS = ("↓", "≡", "▤", "⚙", "ⓘ")
RUNTIMES = ("ffmpeg", "ffprobe", "deno")
ACTIVE = {"Preparing", "Downloading", "Processing", "Cancelling"}
BROWSERS = ("Chrome", "Edge", "Firefox", "Brave")


def clipped(value: str, limit: int) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


def duration_label(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


class MediaVaultApp(ctk.CTk):
    def __init__(self, store: LocalStore | None = None):
        super().__init__(fg_color=BG)
        self.store = store if store is not None else LocalStore()
        self.settings = self.store.settings
        self.title("MediaVault")
        self.geometry("1060x700+44+28")
        self.minsize(910, 610)
        if os.name == "nt" and resource("assets/MediaVault.ico").is_file():
            self.iconbitmap(default=str(resource("assets/MediaVault.ico")))
        with Image.open(resource("assets/mediavault-mark.png")) as mark:
            self.brand_mark = mark.convert("RGBA")
        self.fonts = {
            "hero": ctk.CTkFont("Segoe UI", 32, "bold"),
            "brand": ctk.CTkFont("Segoe UI", 19, "bold"),
            "heading": ctk.CTkFont("Segoe UI", 15, "bold"),
            "body": ctk.CTkFont("Segoe UI", 14),
            "small": ctk.CTkFont("Segoe UI", 12),
        }
        self.url = tk.StringVar()
        self.search = tk.StringVar()
        self.filter = "All formats"
        self.folder = Path(self.settings["folder"])
        self.browser = ""
        self.advanced = False
        self.authorized = tk.BooleanVar(value=False)
        self.preview = None
        self.thumbnail = None
        self.analyzing = False
        self.analysis_id = 0
        self.selected = None
        self.download_message = ""
        self.message_error = False
        self.page = "Download"
        self.events = queue.Queue()
        self.jobs: dict[str, Job] = {}
        self.active_id: str | None = None
        self.latest_id: str | None = None
        self.queue_widgets = {}
        self.tool_check = 0
        self.tool_versions = {}
        self.closing = False
        self.toast = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.sidebar = ctk.CTkFrame(self, width=194, corner_radius=0, fg_color=SURFACE)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_columnconfigure(0, weight=1)
        self.sidebar.grid_rowconfigure(6, weight=1)
        self.brand(self.sidebar).grid(
            row=0, column=0, sticky="w", padx=23, pady=(29, 32)
        )
        self.nav = {}
        for index, (page, icon) in enumerate(zip(PAGES, ICONS), 1):
            button = self.button(self.sidebar, page, lambda p=page: self.show(p))
            button.configure(anchor="w", height=42)
            button.grid(row=index, column=0, sticky="ew", padx=13, pady=3)
            self.nav[page] = (button, icon)
        self.label(self.sidebar, f"v{VERSION}", "small", MUTED, translate=False).grid(
            row=7, column=0, sticky="w", padx=23, pady=20
        )
        self.panel = ctk.CTkScrollableFrame(self, fg_color=BG, corner_radius=0,
                                            scrollbar_button_color=BORDER, scrollbar_button_hover_color=MUTED)
        self.panel.grid(row=0, column=1, sticky="nsew", padx=(22, 16), pady=(8, 8))
        self.url.trace_add("write", self.url_changed)
        self.search.trace_add("write", self.search_changed)
        self.show("Download")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(70, self.poll)

    def t(self, text: str) -> str:
        return STRINGS.get(text, text) if self.settings["language"] == "es" else text

    def label(self, parent, text, font="body", color=TEXT, translate=True, **kwargs):
        return ctk.CTkLabel(parent, text=self.t(text) if translate else text, font=self.fonts[font],
                            text_color=color, anchor="w", justify="left", **kwargs)

    def brand(self, parent, size=27):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        mark = ctk.CTkImage(self.brand_mark, size=(size, size))
        ctk.CTkLabel(frame, text="", image=mark, width=size, height=size).pack(side="left", padx=(0, 7))
        self.label(frame, "MediaVault", "brand", translate=False).pack(side="left")
        return frame

    def button(self, parent, text, command, primary=False, width=112):
        return ctk.CTkButton(
            parent, text=self.t(text), command=command, height=39, width=width, corner_radius=8,
            font=self.fonts["heading"], fg_color=ACCENT if primary else ELEVATED,
            hover_color="#6753DF" if primary else BORDER, text_color="#FFFFFF",
            text_color_disabled=MUTED,
        )

    def entry(self, parent, placeholder):
        return ctk.CTkEntry(parent, placeholder_text=self.t(placeholder), height=42,
                            corner_radius=8, border_width=1, border_color=BORDER,
                            fg_color=BG, text_color=TEXT, font=self.fonts["body"])

    def menu(self, parent, values, value, callback, width=170):
        menu = ctk.CTkOptionMenu(
            parent, values=values, command=callback, height=39, width=width, corner_radius=8,
            font=self.fonts["body"], dropdown_font=self.fonts["body"], fg_color=ELEVATED,
            button_color=ELEVATED, button_hover_color=BORDER, dropdown_fg_color=ELEVATED,
            dropdown_hover_color=BORDER, text_color_disabled=MUTED,
        )
        menu.set(value)
        return menu

    def card(self, parent=None):
        card = ctk.CTkFrame(parent or self.panel, fg_color=SURFACE, corner_radius=12,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x", pady=(0, 13))
        return card

    def row(self, parent, **kwargs):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(fill="x", padx=17, **kwargs)
        return frame

    def heading(self, title, caption):
        self.label(self.panel, title, "hero").pack(anchor="w", pady=(19, 0))
        self.label(self.panel, caption, "body", MUTED).pack(anchor="w", pady=(1, 21))

    def refresh_nav(self):
        busy = sum(job.state in ACTIVE | {"Pending"} for job in self.jobs.values())
        for page, (button, icon) in self.nav.items():
            suffix = f"  ·  {busy}" if page == "Queue" and busy else ""
            button.configure(
                text=f"   {icon}    {self.t(page)}{suffix}",
                fg_color=ELEVATED if self.page == page else "transparent",
                text_color="#D5CCFF" if self.page == page else MUTED,
                hover_color=ELEVATED,
            )

    def show(self, page, reset_scroll=True):
        self.page = page
        for child in self.panel.winfo_children():
            child.destroy()
        self.queue_widgets.clear()
        self.refresh_nav()
        screens = {
            "Download": self.show_download, "Queue": self.show_queue, "Library": self.show_library,
            "Settings": self.show_settings, "About": self.show_about,
        }
        screens[page]()
        if reset_scroll:
            self.panel._parent_canvas.yview_moveto(0)

    def show_download(self):
        self.heading("Download media", "Save videos you own or have permission to download.")
        card = self.card()
        self.label(card, "Link", "heading").pack(anchor="w", padx=17, pady=(11, 3))
        row = self.row(card)
        # CTk's placeholder works when the entry does not have a bound textvariable.
        self.link_entry = self.entry(row, "Paste a video link")
        if self.url.get():
            self.link_entry.insert(0, self.url.get())
        self.link_entry.pack(side="left", fill="x", expand=True)
        self.link_entry.bind("<KeyRelease>", lambda _: self.url.set(self.link_entry.get())
                             if self.link_entry.get() != self.url.get() else None)
        self.link_entry.bind("<Return>", lambda _: self.start_analysis())
        self.button(row, "Paste", self.paste, width=68).pack(side="left", padx=8)
        self.analyze_button = self.button(row, "Analyze", self.start_analysis)
        self.analyze_button.pack(side="left")
        self.platform_label = self.label(card, "", "small", MUTED)
        self.platform_label.pack(anchor="w", padx=17, pady=(1, 7))
        self.refresh_link()

        preview_card = self.card()
        row = self.row(preview_card, pady=12)
        image = ctk.CTkImage(self.thumbnail, size=(144, 81)) if self.thumbnail else None
        thumb = self.label(row, "▧" if not image else "", "hero", MUTED, translate=False,
                           image=image, width=144, height=81, fg_color=ELEVATED, corner_radius=8)
        thumb.configure(anchor="center")
        thumb.pack(side="left", padx=(0, 17))
        detail = ctk.CTkFrame(row, fg_color="transparent")
        detail.pack(side="left", fill="both", expand=True)
        self.label(detail, "Preview", "small", MUTED).pack(anchor="w")
        if self.preview:
            title = self.t("Untitled") if self.preview.title == "Untitled" else self.preview.title
            self.label(detail, clipped(title, 115), "heading", translate=False,
                       wraplength=465).pack(anchor="w")
            fields = [self.preview.platform, self.preview.creator]
            if self.preview.duration is not None:
                fields.append(duration_label(self.preview.duration))
            self.label(detail, clipped("  ·  ".join(filter(None, fields)), 78), "small",
                       MUTED, translate=False).pack(anchor="w")
            if image is None:
                self.label(detail, "Thumbnail unavailable", "small", MUTED).pack(anchor="w")
        else:
            self.label(detail, "Analyzing…" if self.analyzing else
                       "Analyze a link to see available formats.", "heading", wraplength=430).pack(anchor="w")

        output = self.card()
        self.label(output, "Output", "heading").pack(anchor="w", padx=17, pady=(10, 4))
        row = self.row(output, pady=(0, 6))
        self.label(row, "Format and quality", "small", MUTED).pack(side="left")
        values = [option.label for option in self.preview.formats] if self.preview else ["—"]
        menu = self.menu(row, values, self.selected.label if self.selected else "—", self.select_format,
                         width=215)
        menu.pack(side="right")
        if not self.preview:
            menu.configure(state="disabled")
        row = self.row(output, pady=(0, 9))
        self.label(row, self.t("Destination") + "  ·  " + clipped(private_folder(self.folder), 40),
                   "small", MUTED, translate=False).pack(side="left")
        self.button(row, "Choose folder", self.choose_destination, width=142).pack(side="right")

        if self.advanced:
            row = self.row(output, pady=(0, 9))
            self.label(row, "Browser session", "small", MUTED).pack(side="left")
            self.menu(row, [self.t("None"), *BROWSERS], self.browser.title() or self.t("None"),
                      self.set_browser).pack(side="right")
            self.label(output, "Use your signed-in browser when a post requires access.",
                       "small", MUTED).pack(anchor="w", padx=17, pady=(0, 8))
        row = self.row(output, pady=(0, 9))
        self.button(row, ("−  " if self.advanced else "+  ") + self.t("Advanced options"),
                    self.toggle_advanced, width=168).pack(side="left")
        ctk.CTkCheckBox(output, text=self.t("I own this media or have permission to download it."),
                        variable=self.authorized, fg_color=ACCENT, hover_color="#6753DF",
                        border_color=MUTED, font=self.fonts["small"],
                        checkbox_width=17, checkbox_height=17).pack(anchor="w", padx=17, pady=(0, 13))
        footer = self.row(self.panel, pady=(0, 9))
        self.download_status = self.label(
            footer, self.download_message, "small", ERROR if self.message_error else SUCCESS,
            wraplength=400
        )
        self.download_status.pack(side="left", fill="x", expand=True)
        self.enqueue_button = self.button(footer, "Add to queue", self.enqueue, primary=True, width=148)
        self.enqueue_button.pack(side="right")
        self.job_status_row = self.row(self.panel, pady=(0, 10))
        self.job_status = self.label(self.job_status_row, "", "small", MUTED, translate=False, wraplength=440)
        self.job_status.pack(side="left", fill="x", expand=True)
        self.button(self.job_status_row, "View queue", lambda: self.show("Queue")).pack(side="right")
        self.refresh_download_job()
        self.refresh_link()

    def refresh_link(self):
        parsed = parse_link(self.url.get())
        text = parsed[0] if parsed else self.t(
            "Enter a valid link from a supported platform." if self.url.get().strip()
            else "YouTube, X, Instagram and TikTok"
        )
        self.platform_label.configure(text=text, text_color=SUCCESS if parsed else MUTED)
        self.analyze_button.configure(
            text=self.t("Analyzing…" if self.analyzing else "Analyze"),
            state="normal" if parsed and not self.analyzing else "disabled",
        )
        if hasattr(self, "enqueue_button") and self.enqueue_button.winfo_exists():
            self.enqueue_button.configure(state="normal" if self.selected else "disabled")

    def invalidate_preview(self):
        rebuild = self.preview is not None or self.analyzing
        self.analysis_id += 1
        self.preview = self.thumbnail = self.selected = None
        self.analyzing = False
        self.download_message = ""
        self.message_error = False
        return rebuild

    def url_changed(self, *_):
        rebuild = self.invalidate_preview()
        self.authorized.set(False)
        if self.page == "Download":
            # Keep keyboard focus and the insertion point when editing an analyzed link.
            if rebuild:
                cursor = self.link_entry.index("insert")
                self.show("Download", reset_scroll=False)
                self.link_entry.focus_set()
                self.link_entry.icursor(cursor)
            else:
                self.download_status.configure(text="")
                self.refresh_link()

    def paste(self):
        try:
            value = self.clipboard_get().strip()
        except tk.TclError:
            self.download_notice("The clipboard does not contain a link.", True)
            return
        self.link_entry.delete(0, "end")
        self.link_entry.insert(0, value)
        self.url.set(value)
        self.link_entry.focus_set()

    def download_notice(self, message, error=False):
        self.download_message = message
        self.message_error = error
        if self.page == "Download":
            self.download_status.configure(text=self.t(message), text_color=ERROR if error else SUCCESS)

    def start_analysis(self):
        if self.link_entry.get() != self.url.get():
            self.url.set(self.link_entry.get())
        parsed = parse_link(self.url.get())
        if not parsed or self.analyzing:
            return
        self.invalidate_preview()
        request = self.analysis_id
        self.analyzing = True
        platform, url = parsed
        browser, tools = self.browser, self.settings["tools"]
        self.show("Download", reset_scroll=False)

        def work():
            try:
                preview = analyze(url, platform, browser, tools)
                self.events.put(("analysis", request, preview, ""))
                if preview.thumbnail:
                    self.events.put(("thumbnail", request, fetch_thumbnail(preview.thumbnail)))
            except Exception as exc:
                self.events.put(("analysis", request, None, error_key(exc)))

        threading.Thread(target=work, daemon=True, name="MediaVaultAnalysis").start()

    def select_format(self, label):
        self.selected = next(option for option in self.preview.formats if option.label == label)

    def choose_destination(self):
        chosen = filedialog.askdirectory(parent=self, initialdir=self.folder)
        if chosen:
            self.folder = Path(chosen)
            self.show("Download", reset_scroll=False)

    def toggle_advanced(self):
        self.advanced = not self.advanced
        self.show("Download", reset_scroll=False)

    def set_browser(self, name):
        self.browser = name.lower() if name in BROWSERS else ""
        self.invalidate_preview()
        self.show("Download", reset_scroll=False)

    def enqueue(self):
        if self.link_entry.get() != self.url.get():
            self.url.set(self.link_entry.get())
        parsed = parse_link(self.url.get())
        if not (parsed and self.selected and self.preview):
            return
        if not self.authorized.get():
            self.download_notice("Confirm you own the media or have permission to download it.", True)
            return
        if not find_ffmpeg(self.settings["tools"]):
            self.download_notice("Install FFmpeg and FFprobe together, then check Settings.", True)
            return
        job = Job(uuid4().hex, parsed[1], self.preview, self.selected, self.folder, self.browser,
                  self.settings["tools"], threading.Event())
        self.jobs[job.id] = job
        self.latest_id = job.id
        self.download_notice("Added to queue")
        self.refresh_nav()
        self.run_next()
        self.refresh_download_job()

    def run_next(self):
        if self.active_id or self.closing:
            return
        job = next((job for job in self.jobs.values() if job.state == "Pending"), None)
        if not job:
            return
        self.active_id = job.id
        job.state = "Preparing"

        def work():
            try:
                path = download(job, lambda state, fraction, speed:
                                self.events.put(("progress", job.id, state, fraction, speed)))
                self.events.put(("done", job.id, "Completed", path, ""))
            except Cancelled:
                self.events.put(("done", job.id, "Cancelled", None, ""))
            except Exception as exc:
                self.events.put(("done", job.id, "Failed", None, error_key(exc)))

        threading.Thread(target=work, daemon=True, name="MediaVaultDownload").start()

    def show_queue(self):
        self.heading("Queue", "Track and manage downloads for this session.")
        if not self.jobs:
            self.empty("No downloads in the queue.")
        for job in reversed(tuple(self.jobs.values())):
            row = self.row(self.card(), pady=13)
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=(0, 14))
            self.label(info, clipped(job.preview.title, 64), "heading", translate=False).pack(anchor="w")
            self.label(info, f"{job.preview.platform}  ·  {job.format.label}", "small", MUTED,
                       translate=False).pack(anchor="w")
            status = self.label(info, "", "small", MUTED, wraplength=460)
            status.pack(anchor="w", pady=(3, 0))
            bar = ctk.CTkProgressBar(info, height=5, progress_color=ACCENT, fg_color=ELEVATED)
            bar.pack(fill="x", pady=(7, 0))
            bar.set(job.progress or 0)
            action = self.button(row, "Cancel", lambda j=job: self.job_action(j), width=111)
            action.pack(side="right")
            self.queue_widgets[job.id] = (status, bar, action)
            self.update_job(job)

    def job_caption(self, job):
        caption = self.t(job.state)
        if job.progress is not None and job.state in ACTIVE:
            caption += f"  ·  {job.progress:.0%}"
        if job.speed and job.state == "Downloading":
            caption += f"  ·  {job.speed / 1_000_000:.1f} MB/s"
        if job.error:
            caption += "  ·  " + self.t(job.error)
        return caption

    def refresh_download_job(self):
        if self.page != "Download":
            return
        job = self.jobs.get(self.active_id or self.latest_id)
        if not job:
            self.job_status_row.pack_forget()
            return
        if not self.job_status_row.winfo_manager():
            self.job_status_row.pack(fill="x", padx=17, pady=(0, 10))
        caption = f"{clipped(job.preview.title, 44)}  ·  {self.job_caption(job)}"
        self.job_status.configure(text=caption, text_color=ERROR if job.state == "Failed" else
                                  SUCCESS if job.state == "Completed" else MUTED)

    def update_job(self, job):
        self.refresh_download_job()
        if job.id not in self.queue_widgets:
            return
        status, bar, action = self.queue_widgets[job.id]
        caption = self.job_caption(job)
        status.configure(text=caption, text_color=ERROR if job.state == "Failed" else
                         SUCCESS if job.state == "Completed" else MUTED)
        if job.progress is None and job.state in ACTIVE:
            if bar.cget("mode") != "indeterminate":
                bar.configure(mode="indeterminate")
                bar.start()
        else:
            bar.stop()
            bar.configure(mode="determinate")
            bar.set(job.progress or 0)
        label = "Open folder" if job.state == "Completed" else (
            "Retry" if job.state in {"Failed", "Cancelled"} else "Cancel"
        )
        action.configure(text=self.t(label), state="disabled" if job.state == "Cancelling" else "normal")

    def job_action(self, job):
        if job.state == "Completed":
            self.open_folder(job.output.parent)
        elif job.state in {"Failed", "Cancelled"}:
            job.cancel.clear()
            job.state, job.error, job.progress, job.speed = "Pending", "", None, 0
            self.run_next()
        elif job.state == "Pending":
            job.state = "Cancelled"
        elif job.state in ACTIVE:
            job.cancel.set()
            job.state = "Cancelling"
        self.update_job(job)
        self.refresh_nav()

    def empty(self, message, parent=None):
        self.label(self.card(parent), message, "body", MUTED).pack(anchor="w", padx=18, pady=23)

    def show_library(self):
        self.heading("Library", "Browse files downloaded with MediaVault.")
        row = self.row(self.card(), pady=12)
        entry = self.entry(row, "Search by title or filename")
        if self.search.get():
            entry.insert(0, self.search.get())
        entry.bind("<KeyRelease>", lambda _: self.search.set(entry.get()))
        entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        values = ["All formats", "MP4", "MP3"]
        self.menu(row, list(map(self.t, values)), self.t(self.filter),
                  lambda value: self.set_filter(next(v for v in values if self.t(v) == value))).pack(side="right")
        self.library_rows = ctk.CTkFrame(self.panel, fg_color="transparent")
        self.library_rows.pack(fill="x")
        self.render_library()

    def set_filter(self, value):
        self.filter = value
        self.render_library()

    def search_changed(self, *_):
        if self.page == "Library":
            self.render_library()

    def render_library(self):
        for child in self.library_rows.winfo_children():
            child.destroy()
        query = self.search.get().strip().casefold()
        count = 0
        for item in self.store.library:
            path = Path(item["path"])
            if self.filter != "All formats" and self.filter != item["mode"]:
                continue
            if query not in (item["title"] + " " + path.name).casefold():
                continue
            count += 1
            row = self.row(self.card(self.library_rows), pady=11)
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True)
            self.label(info, clipped(item["title"], 64), "heading", translate=False).pack(anchor="w")
            sub = f'{item["mode"]}  ·  {item["platform"]}  ·  {private_folder(path.parent)}'
            if not path.is_file():
                sub += "  ·  " + self.t("File missing")
            self.label(info, clipped(sub, 70), "small", MUTED, translate=False).pack(anchor="w")
            self.button(row, "Open folder", lambda p=path.parent: self.open_folder(p)).pack(side="right")
        if not count:
            self.empty("No files match your search." if self.store.library else "No downloaded files yet.",
                       self.library_rows)

    def setting_row(self, card, key):
        row = self.row(card, pady=(0, 9))
        self.label(row, key, "body").pack(side="left")
        return row

    def show_settings(self):
        self.heading("Settings", "Set your defaults and check the media engine.")
        card = self.card()
        self.label(card, "Preferences", "heading").pack(anchor="w", padx=17, pady=12)
        languages = {"English": "en", "Español": "es"}
        self.menu(self.setting_row(card, "Language"), list(languages),
                  "English" if self.settings["language"] == "en" else "Español",
                  lambda v: self.set_setting("language", languages[v])).pack(side="right")
        folder_row = self.setting_row(card, "Default destination")
        self.button(folder_row, "Choose folder", lambda: self.choose_setting_folder("folder")).pack(side="right")
        self.label(folder_row, clipped(private_folder(Path(self.settings["folder"])), 34),
                   "small", MUTED, translate=False).pack(side="right", padx=10)
        self.menu(self.setting_row(card, "Default format"), ["MP4", "MP3"], self.settings["mode"],
                  lambda v: self.set_setting("mode", v)).pack(side="right")
        qualities = {self.t("Best available"): 0, "4K": 2160, "1080p": 1080, "720p": 720}
        self.menu(self.setting_row(card, "Default video quality"), list(qualities),
                  next(k for k, v in qualities.items() if v == self.settings["quality"]),
                  lambda v: self.set_setting("quality", qualities[v])).pack(side="right")
        switch = ctk.CTkSwitch(self.setting_row(card, "Completion notifications"), text="",
                               width=45, progress_color=ACCENT,
                               command=lambda: self.set_setting("notifications", bool(switch.get())))
        if self.settings["notifications"]:
            switch.select()
        switch.pack(side="right")
        self.label(card, "Show an in-app alert when a download completes.", "small", MUTED).pack(
            anchor="w", padx=17, pady=(0, 9))
        tools = self.card()
        header = self.row(tools, pady=10)
        self.label(header, "Media engine", "heading").pack(side="left")
        self.button(header, "Refresh", self.check_tools, width=90).pack(side="right")
        self.tool_labels = {}
        for name in RUNTIMES:
            row = self.setting_row(tools, name)
            label = self.label(row, "", "small", MUTED)
            label.pack(side="right")
            self.tool_labels[name] = label
        self.update_tools()
        row = self.setting_row(tools, "Tools folder")
        self.button(row, "Choose folder", lambda: self.choose_setting_folder("tools")).pack(side="right")
        if self.settings["tools"]:
            self.button(row, "Use automatic", lambda: self.set_setting("tools", "")).pack(side="right", padx=7)
        folder = self.settings["tools"]
        self.label(row, clipped(private_folder(Path(folder)), 30) if folder else self.t("Automatic"),
                   "small", MUTED, translate=False).pack(side="right", padx=7)
        self.label(tools, "FFmpeg and FFprobe handle downloads. Deno enables full YouTube format support.",
                   "small", MUTED, wraplength=545).pack(anchor="w", padx=17, pady=(0, 3))
        links = self.row(tools, pady=(2, 12))
        self.button(links, "Get FFmpeg", lambda: webbrowser.open(FFMPEG_DOWNLOAD)).pack(side="left", padx=(0, 8))
        self.button(links, "Get Deno", lambda: webbrowser.open(DENO_DOWNLOAD)).pack(side="left")
        self.label(self.panel, f"{self.t('Version')} {VERSION}", "small", MUTED,
                   translate=False).pack(anchor="w", pady=(0, 12))

    def choose_setting_folder(self, key):
        chosen = filedialog.askdirectory(parent=self, initialdir=self.settings[key] or None)
        if chosen:
            self.set_setting(key, chosen)

    def set_setting(self, key, value):
        previous = self.settings[key]
        self.settings[key] = value
        if not self.save_store():
            self.settings[key] = previous
        if key == "folder":
            self.folder = Path(self.settings[key])
        elif key == "tools":
            self.tool_check += 1
            self.tool_versions = {}
            self.invalidate_preview()
        self.show("Settings", reset_scroll=False)

    def check_tools(self):
        self.tool_check += 1
        request = self.tool_check
        tools = self.settings["tools"]
        self.tool_versions = {}
        for label in self.tool_labels.values():
            label.configure(text=self.t("Checking…"), text_color=MUTED)

        def work():
            versions = {}
            for name, path in media_tools(tools).items():
                if path is None:
                    continue
                try:
                    result = subprocess.run(
                        [str(path), "--version" if name == "deno" else "-version"],
                        capture_output=True, encoding="utf-8", errors="replace", timeout=5,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
                    )
                    words = result.stdout.splitlines()[0].split()
                    versions[name] = words[1 if name == "deno" else 2]
                except (OSError, subprocess.SubprocessError, IndexError):
                    versions[name] = None
            self.events.put(("tools", request, versions))

        threading.Thread(target=work, daemon=True, name="MediaVaultToolCheck").start()

    def update_tools(self):
        for name, path in media_tools(self.settings["tools"]).items():
            label = self.tool_labels[name]
            healthy = path is not None and self.tool_versions.get(name, True) is not None
            text = self.t("Available" if healthy else "Missing")
            if healthy:
                version = self.tool_versions.get(name)
                source = "System"
                if self.settings["tools"] and path.parent == Path(self.settings["tools"]):
                    source = "Custom"
                text += "  ·  " + self.t(source)
                if version:
                    text += "  ·  " + clipped(version, 34)
            label.configure(text=text, text_color=SUCCESS if healthy else ERROR)

    def show_about(self):
        self.heading("About", "An app for saving and organizing authorized media.")
        card = self.card()
        row = self.row(card, pady=(16, 8))
        self.brand(row, size=32).pack(side="left")
        self.label(row, f"v{VERSION}", "small", MUTED, translate=False).pack(side="left", padx=12)
        self.label(card, "Developed by Veyr (@veyrnode)", "body").pack(anchor="w", padx=17)
        row = self.row(card, pady=15)
        self.button(row, "GitHub", lambda: webbrowser.open(GITHUB)).pack(side="left", padx=(0, 8))
        self.button(row, "X", lambda: webbrowser.open(SOCIAL), width=55).pack(side="left")
        card = self.card()
        self.label(card, "Privacy", "heading").pack(anchor="w", padx=17, pady=(13, 0))
        self.label(card, "Settings and file history stay on this device.",
                   "body", MUTED).pack(anchor="w", padx=17, pady=(1, 13))
        card = self.card()
        self.label(card, "Third-party credits", "heading").pack(anchor="w", padx=17, pady=(13, 0))
        self.label(card, "yt-dlp · yt-dlp-ejs · FFmpeg · Deno · CustomTkinter · Pillow · curl_cffi",
                   "small", MUTED, translate=False, wraplength=550).pack(anchor="w", padx=17, pady=(2, 13))

    def save_store(self):
        try:
            self.store.save()
            return True
        except OSError:
            self.alert("Could not save your local settings or history.", ERROR)
            return False

    def open_folder(self, path):
        try:
            if not path.is_dir():
                raise OSError
            if os.name == "nt":
                os.startfile(path)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
        except OSError:
            self.alert("This folder is unavailable.", ERROR)

    def alert(self, message, color=SUCCESS):
        if self.toast is not None:
            self.toast.destroy()
        toast = self.label(self, message, "body", color, fg_color=ELEVATED, corner_radius=10,
                           padx=18, pady=10)
        self.toast = toast
        toast.place(relx=0.98, rely=0.025, anchor="ne")

        def dismiss():
            if self.toast is toast:
                toast.destroy()
                self.toast = None

        self.after(4200, dismiss)

    def poll(self):
        while True:
            try:
                kind, identifier, *payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind in {"analysis", "thumbnail"} and identifier == self.analysis_id:
                if kind == "analysis":
                    self.preview, self.download_message = payload
                    self.message_error = bool(self.download_message)
                    self.analyzing = False
                    if self.preview:
                        self.selected = default_format(self.preview.formats, self.settings["mode"],
                                                       self.settings["quality"])
                else:
                    self.thumbnail = payload[0]
                if self.page == "Download":
                    self.show("Download", reset_scroll=False)
            elif kind == "progress":
                job = self.jobs[identifier]
                if job.state != "Cancelling":
                    job.state, job.progress, job.speed = payload
                    self.update_job(job)
            elif kind == "done":
                self.finish_job(self.jobs[identifier], *payload)
                if self.closing:
                    self.destroy()
                    return
            elif kind == "tools" and identifier == self.tool_check:
                self.tool_versions = payload[0]
                if self.page == "Settings":
                    self.update_tools()
        self.after(70, self.poll)

    def finish_job(self, job, state, path, error):
        job.state, job.output, job.error = state, path, error
        job.progress, job.speed = (1.0 if path else None), 0
        if path:
            try:
                self.store.record(job.preview.title, path, job.preview.platform, job.format.mode)
                if self.settings["notifications"]:
                    self.alert("Completed")
            except OSError:
                self.alert("Could not save your local settings or history.", ERROR)
            if self.page == "Library":
                self.render_library()
        self.update_job(job)
        self.active_id = None
        self.run_next()
        self.refresh_download_job()
        if self.active_id:
            self.update_job(self.jobs[self.active_id])
        self.refresh_nav()

    def close(self):
        if self.closing:
            return
        pending = any(job.state == "Pending" for job in self.jobs.values())
        if (self.active_id or pending) and not messagebox.askyesno(
            self.t("Close MediaVault?"),
            self.t("Closing cancels pending work. Active processing may take a moment to stop."),
            parent=self,
        ):
            return
        if self.active_id:
            self.closing = True
            for job in self.jobs.values():
                if job.state == "Pending":
                    job.state = "Cancelled"
            self.job_action(self.jobs[self.active_id])
            self.show("Queue")
            self.alert("Waiting for the active download to stop…", MUTED)
        else:
            self.destroy()


def main():
    ctk.set_appearance_mode("dark")
    MediaVaultApp().mainloop()


if __name__ == "__main__":
    if "--build-check" in sys.argv:
        import yt_dlp_ejs

        required = ("assets/MediaVault.ico", "assets/mediavault-mark.png", "LICENSE",
                    "third-party-licenses/Python-LICENSE.txt")
        raise SystemExit(0 if all(resource(name).is_file() for name in required) else 1)
    main()
