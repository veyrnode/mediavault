"""MediaVault desktop interface. Workers report through a queue to the Tk thread."""

from __future__ import annotations

import ctypes
import math
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog
from uuid import uuid4

import customtkinter as ctk
from PIL import Image

from companion import MASCOT, VEYR, Companion
from core import (
    DENO_DOWNLOAD, EXPORTING, EXPORT_LABELS, FETCHING_SOURCE, FFMPEG_DOWNLOAD, GITHUB, SOCIAL, SUPPORT_URL, VERSION,
    X_GUEST_DENIED, Cancelled, ExportProfile, FragmentBatch, Job,
    LocalStore, analyze_choices,
    audio_waveform, default_format, download, error_key, export_formats, fetch_thumbnail, find_ffmpeg, media_tools,
    parse_link, preview_frames, private_folder, resource, timecode,
)
from file_drag import drag_file
from locale_es import STRINGS
from interface import (
    ACCENT, BG, BORDER, COBALT, ELEVATED, ERROR, MUTED, SIDEBAR, SUCCESS, SURFACE, TEXT,
    Action, Field, FloatingMenu, Motion, Progress, ease, symbol, tone, window_theme,
)
from profiles import ProfileDialog
from trim_editor import TrimEditor


PAGES = ("Download", "Queue", "Library", "Settings", "About")
SUPPORT_PAGE = "Support Veyr"
SUPPORT_RED = ("#B6223D", "#FF596F")
RUNTIMES = ("ffmpeg", "ffprobe", "deno")
ACTIVE = {"Preparing", "Downloading", "Processing", "Cancelling", FETCHING_SOURCE, EXPORTING, "Exporting proxy"}
BROWSERS = ("Chrome", "Edge", "Firefox", "Brave")
PREVIEW_IDLE_TIMEOUT = 55


def clipped(value: str, limit: int) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


def duration_label(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def companion_stage(state):
    return {FETCHING_SOURCE: "Downloading", EXPORTING: "Processing", "Exporting proxy": "Processing"}.get(state, state)


class MediaVaultApp(ctk.CTk):
    def __init__(self, store: LocalStore | None = None):
        workspace = store if store is not None else LocalStore()
        ctk.set_appearance_mode(workspace.settings["theme"])
        super().__init__(fg_color=BG)
        self.store = workspace
        self.settings = self.store.settings
        self.motion = Motion(self, lambda: self.settings["motion"])
        self.popup = FloatingMenu(self, self.motion)
        self.title("MediaVault")
        self.geometry("1080x732+44+28")
        self.minsize(920, 625)
        self.bind("<Map>", lambda e: window_theme(self) if e.widget is self else None, add="+")
        self.bind("<FocusIn>", self.reveal_keyboard_focus, add="+")
        if os.name == "nt" and resource("assets/MediaVault.ico").is_file():
            self.iconbitmap(default=str(resource("assets/MediaVault.ico")))
        with Image.open(resource("assets/mediavault-mark.png")) as mark:
            self.brand_mark = mark.convert("RGBA")
        light_mark = Image.new("RGBA", self.brand_mark.size, TEXT[0])
        light_mark.putalpha(self.brand_mark.getchannel("A"))
        dark_mark = Image.new("RGBA", self.brand_mark.size, TEXT[1])
        dark_mark.putalpha(self.brand_mark.getchannel("A"))
        self.neutral_marks = light_mark, dark_mark
        self.fonts = {
            "hero": ctk.CTkFont("Segoe UI", 36, "bold"),
            "brand": ctk.CTkFont("Segoe UI", 18, "bold"),
            "heading": ctk.CTkFont("Segoe UI", 15, "bold"),
            "title": ctk.CTkFont("Segoe UI", 18, "bold"),
            "body": ctk.CTkFont("Segoe UI", 14),
            "small": ctk.CTkFont("Segoe UI", 12),
            "mono": ctk.CTkFont("Consolas", 12),
        }
        self.url = tk.StringVar()
        self.search = tk.StringVar()
        self.filter = "All formats"
        self.folder = Path(self.settings["folder"])
        self.browser = ""
        self.advanced = False
        self.authorized = tk.BooleanVar(value=False)
        self.preview = None
        self.video_choices = ()
        self.thumbnails = {}
        self.thumbnail = None
        self.analyzing = False
        self.analysis_id = 0
        self.selected = None
        self.clips = ()
        self.include_proxy = False
        saved_profile = self.settings.get("active_profile", "")
        self.profile_key = saved_profile if saved_profile in self.store.profiles else ""
        if self.profile_key:
            self.folder = Path(self.store.profiles[self.profile_key].folder)
        self.profile_dialog = None
        self.trim_editor = None
        self.trim_serial = 0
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
        self.close_dialog = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.sidebar = ctk.CTkFrame(self, width=208, corner_radius=0, fg_color=SIDEBAR)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_columnconfigure(0, weight=1)
        pages = (*PAGES, SUPPORT_PAGE) if SUPPORT_URL else PAGES
        companion_row = len(pages) + 1
        self.sidebar.grid_rowconfigure(companion_row, weight=1)
        self.brand(self.sidebar).grid(
            row=0, column=0, sticky="w", padx=21, pady=(25, 22)
        )
        self.nav = {}
        for index, page in enumerate(pages, 1):
            support = page == SUPPORT_PAGE
            button = self.button(self.sidebar, page, lambda p=page: self.navigate(p), role="nav",
                                 icon="heart" if support else page.lower(),
                                 icon_color=SUPPORT_RED if support else None, height=40, align="left")
            button.grid(row=index, column=0, sticky="ew", padx=12, pady=2)
            self.nav[page] = button
        footer = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        footer.grid(row=companion_row + 1, column=0, sticky="ew", padx=13, pady=(9, 12))
        self.label(footer, f"v{VERSION}", "mono", MUTED, translate=False).pack(side="left", padx=7)
        self.theme_button = self.button(footer, "", self.toggle_theme, width=37, height=32, role="plain")
        self.theme_button.pack(side="right")
        self.apply_theme()
        self.companion = Companion(self.sidebar, self, row=companion_row)
        self.viewport = ctk.CTkScrollableFrame(self, fg_color=BG, corner_radius=0,
                                            scrollbar_fg_color=BG,
                                            scrollbar_button_color=BORDER, scrollbar_button_hover_color=MUTED)
        self.viewport.grid(row=0, column=1, sticky="nsew", padx=(25, 17), pady=(4, 6))
        self.viewport._scrollbar.configure(width=10, border_spacing=2)
        self.page_space = ctk.CTkFrame(self.viewport, height=18, corner_radius=0, fg_color=BG)
        self.page_space.pack(fill="x")
        self.panel = ctk.CTkFrame(self.viewport, fg_color=BG, corner_radius=0)
        self.panel.pack(fill="both", expand=True, padx=(8, 12))
        self.url.trace_add("write", self.url_changed)
        self.search.trace_add("write", self.search_changed)
        self.authorized.trace_add("write", self.update_permission)
        self.show("Download")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(70, self.poll)

    def t(self, text: str) -> str:
        return STRINGS.get(text, text) if self.settings["language"] == "es" else text

    def reveal_keyboard_focus(self, event):
        if not hasattr(self, "panel") or isinstance(event.widget, tk.Toplevel):
            return
        widget = event.widget
        parent = widget
        while parent is not None and parent is not self.panel:
            parent = getattr(parent, "master", None)
        if parent is None:
            return
        canvas = self.viewport._parent_canvas
        top = widget.winfo_rooty() - canvas.winfo_rooty()
        bottom = top + widget.winfo_height()
        height = canvas.winfo_height()
        region = canvas.bbox("all")
        if region and (top < 0 or bottom > height):
            offset = top - 8 if top < 0 else bottom - height + 8
            canvas.yview_moveto(max(0, (canvas.canvasy(0) + offset) / max(1, region[3])))

    def label(self, parent, text, font="body", color=TEXT, translate=True, **kwargs):
        return ctk.CTkLabel(parent, text=self.t(text) if translate else text, font=self.fonts[font],
                            text_color=color, anchor="w", justify="left", **kwargs)

    def brand(self, parent, size=27):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        mark = ctk.CTkImage(*self.neutral_marks, size=(size, size))
        ctk.CTkLabel(frame, text="", image=mark, width=size, height=size).pack(side="left", padx=(0, 7))
        self.label(frame, "MediaVault", "brand", translate=False).pack(side="left")
        return frame

    def button(self, parent, text, command, primary=False, width=112, **kwargs):
        return Action(parent, self.motion, text=self.t(text), command=command, width=width,
                      role=kwargs.pop("role", "primary" if primary else "quiet"), **kwargs)

    def entry(self, parent, placeholder):
        field = Field(parent, self.motion, placeholder_text=self.t(placeholder), height=44,
                      corner_radius=9, border_width=1, border_color=BORDER, fg_color=BG,
                      text_color=TEXT, placeholder_text_color=MUTED, font=self.fonts["body"])
        return field

    def menu(self, parent, values, value, callback, width=170):
        menu = self.button(parent, "", None, width=width, align="left", tail="chevron",
                           font=("Segoe UI", 13))
        menu.configure(text=value, command=lambda: self.popup.show(menu, values, callback))
        return menu

    def card(self, parent=None):
        card = ctk.CTkFrame(parent or self.panel, fg_color=SURFACE, corner_radius=15,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x", pady=(0, 13))
        return card

    def row(self, parent, **kwargs):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(fill="x", padx=17, **kwargs)
        return frame

    def heading(self, title, caption):
        self.label(self.panel, title, "hero").pack(anchor="w")
        self.label(self.panel, caption, "body", MUTED).pack(anchor="w", pady=(1, 17))

    def apply_theme(self):
        ctk.set_appearance_mode(self.settings["theme"])
        dark = self.settings["theme"] == "dark"
        self.theme_button.configure(icon="sun" if dark else "moon",
                                    hint=self.t("Switch to light mode" if dark else "Switch to dark mode"))
        if self.page == "Settings" and hasattr(self, "theme_choices"):
            for name, action in self.theme_choices.items():
                if action.winfo_exists():
                    action.select(name.lower() == self.settings["theme"])
        if hasattr(self, "preview_thumb") and self.preview_thumb.winfo_exists():
            redraw = getattr(self.preview_thumb, "preview_icon", None)
            if redraw:
                redraw()
        window_theme(self)

    def toggle_theme(self):
        self.set_setting("theme", "light" if self.settings["theme"] == "dark" else "dark")

    def navigate(self, page):
        if self.page != page:
            self.show(page)

    def refresh_nav(self):
        busy = sum(job.state in ACTIVE | {"Pending"} for job in self.jobs.values())
        for page, button in self.nav.items():
            suffix = f"  ·  {busy}" if page == "Queue" and busy else ""
            text = self.t(page) + suffix
            if button.cget("text") != text:
                button.configure(text=text)
            if button.selected != (self.page == page):
                button.select(self.page == page)

    def show(self, page, reset_scroll=True):
        self.popup.close()
        self.page = page
        for child in self.panel.winfo_children():
            child.destroy()
        self.queue_widgets.clear()
        self.refresh_nav()
        screens = {
            "Download": self.show_download, "Queue": self.show_queue, "Library": self.show_library,
            "Settings": self.show_settings, "About": self.show_about, SUPPORT_PAGE: self.show_support,
        }
        screens[page]()
        if reset_scroll:
            self.viewport._parent_canvas.yview_moveto(0)
            self.page_space.configure(height=27)
            self.motion.start(self.page_space, "arrival", .21,
                              lambda amount: self.page_space.configure(height=round(27 - 9 * ease(amount))))

    def show_download(self):
        self.heading("Download media", "Save videos you own or have permission to download.")
        card = self.card()
        head = self.row(card, pady=(13, 7))
        self.label(head, "Link", "heading").pack(side="left")
        self.platform_label = self.label(head, "", "mono", MUTED)
        self.platform_label.pack(side="right")
        row = self.row(card, pady=(0, 13))
        # CTk's placeholder works when the entry does not have a bound textvariable.
        self.link_entry = self.entry(row, "Paste a video link")
        if self.url.get():
            self.link_entry.insert(0, self.url.get())
        self.link_entry.pack(side="left", fill="x", expand=True)
        self.link_entry.bind("<KeyRelease>", lambda _: self.url.set(self.link_entry.get())
                             if self.link_entry.get() != self.url.get() else None)
        self.link_entry.bind("<Return>", lambda _: self.start_analysis())
        self.link_entry.bind("<<Paste>>", self.paste_from_keyboard)
        self.button(row, "Paste", self.paste, width=94, height=44, icon="paste").pack(side="left", padx=7)
        self.analyze_button = self.button(row, "Analyze", self.start_analysis, primary=True,
                                          width=112, height=44, tail="arrow", align="left")
        self.analyze_button.pack(side="left")
        self.refresh_link()

        preview_card = self.card()
        if len(self.video_choices) > 1:
            picker = self.row(preview_card, pady=(10, 0))
            self.label(picker, "Video to download", "heading").pack(side="left", padx=(0, 10))
            names = {}
            for index, choice in enumerate(self.video_choices, 1):
                label = self.t(choice.origin) if choice.origin else choice.title
                names[f"{index}  ·  {clipped(label, 31)}"] = choice
            selected = next(name for name, choice in names.items() if choice is self.preview)
            self.menu(picker, tuple(names), selected, lambda name: self.select_video(names[name]),
                      width=258).pack(side="right")
        row = self.row(preview_card, pady=10)
        image = ctk.CTkImage(self.thumbnail, size=(128, 72)) if self.thumbnail else None
        if image:
            thumb = self.label(row, "", image=image, width=128, height=72)
        else:
            thumb = ctk.CTkFrame(row, width=128, height=72, fg_color=ELEVATED, corner_radius=9)
            canvas = tk.Canvas(thumb, highlightthickness=0, borderwidth=0)
            canvas.place(relx=.5, rely=.5, anchor="center", width=40, height=40)

            def preview_icon(_event=None):
                canvas.configure(bg=tone(ELEVATED))
                canvas.delete("all")
                symbol(canvas, "play", 20, 20, 1.24, tone(MUTED))

            canvas.bind("<Map>", preview_icon)
            thumb.preview_icon = preview_icon
        thumb.pack(side="left", padx=(0, 17))
        self.preview_thumb = thumb
        detail = ctk.CTkFrame(row, fg_color="transparent")
        detail.pack(side="left", fill="both", expand=True)
        self.label(detail, "Preview", "small", MUTED).pack(anchor="w")
        if self.preview:
            title = self.t("Untitled") if self.preview.title == "Untitled" else self.preview.title
            self.label(detail, clipped(title, 115), "title", translate=False,
                       wraplength=465).pack(anchor="w")
            fields = [self.preview.platform, self.preview.creator]
            if self.preview.duration is not None:
                fields.append(duration_label(self.preview.duration))
            self.label(detail, clipped("  ·  ".join(filter(None, fields)), 78), "mono",
                       MUTED, translate=False).pack(anchor="w")
            if image is None:
                self.label(detail, "Thumbnail unavailable", "small", MUTED).pack(anchor="w")
            if self.can_trim():
                trim = self.button(row, "Cut workspace", self.open_trim, width=150, icon="trim")
                trim.pack(side="right", padx=(7, 0), before=detail)
                if self.clips:
                    first = self.clips[0]
                    summary = (f"{timecode(first.start)} – {timecode(first.end)}" if len(self.clips) == 1 else
                               self.t("{count} fragments selected").format(count=len(self.clips)))
                    self.label(detail, summary, "mono", TEXT, translate=False).pack(anchor="w")
        else:
            self.label(detail, "Analyzing…" if self.analyzing else
                       "Analyze a link to see available formats.", "heading", wraplength=430).pack(anchor="w")
            if self.analyzing:
                progress = Progress(detail, self.motion, height=4, fg_color=ELEVATED, progress_color=ACCENT,
                                    mode="indeterminate", indeterminate_speed=.75)
                progress.pack(fill="x", pady=(8, 0), padx=(0, 12))
                if self.settings["motion"]:
                    progress.start()

        output = self.card()
        self.label(output, "Output", "heading").pack(anchor="w", padx=17, pady=(12, 4))
        row = self.row(output, pady=(0, 5))
        self.label(row, "Format and quality", "body").pack(side="left")
        formats = self.output_formats() if self.preview else ()
        values = [self.t(option.label) for option in formats] or ["—"]
        menu = self.menu(row, values, self.t(self.selected.label) if self.selected else "—", self.select_format,
                         width=238)
        menu.pack(side="right")
        if not self.preview:
            menu.configure(state="disabled")
        if self.selected and self.selected.mode == "PRORES":
            pair_row = self.row(output, pady=(0, 5))
            self.button(pair_row, "Include H.264 proxy", self.toggle_export_proxy,
                        role="check", align="left", selected=self.include_proxy, height=32).pack(fill="x")
        row = self.row(output, pady=(0, 9))
        self.label(row, self.t("Destination") + "  ·  " + clipped(private_folder(self.folder), 40),
                   "small", MUTED, translate=False).pack(side="left")
        self.button(row, "Choose folder", self.choose_destination, width=172, icon="folder").pack(side="right")
        if self.store.profiles:
            row = self.row(output, pady=(0, 5))
            self.label(row, "Export profile", "body").pack(side="left")
            names = self.profile_names()
            selected = next(name for name, key in names.items() if key == self.profile_key)
            self.menu(row, tuple(names), selected, lambda name: self.apply_profile(names[name])).pack(side="right")
        current = self.store.profiles.get(self.profile_key)
        name = "Edit profile" if current else "Save as profile"
        if current:
            self.button(row, "New profile", lambda: self.open_profile(from_download=True),
                        width=116, role="plain").pack(side="right", padx=(0, 4))
        self.button(row, name, lambda: self.open_profile(current, from_download=True),
                    width=146, role="plain").pack(side="right", padx=(0, 5))

        row = self.row(output)
        self.advanced_button = self.button(row, "Advanced options", self.toggle_advanced, width=176,
                                            role="plain", align="left", height=34,
                                            tail="chevron_up" if self.advanced else "chevron",
                                            font=("Segoe UI", 13))
        self.advanced_button.pack(side="left")
        self.advanced_frame = ctk.CTkFrame(output, fg_color="transparent")
        inner = self.row(self.advanced_frame, pady=(5, 6))
        self.label(inner, "Browser session", "body").pack(side="left")
        self.menu(inner, [self.t("None"), *BROWSERS], self.browser.title() or self.t("None"),
                  self.set_browser).pack(side="right")
        self.label(self.advanced_frame, "Use your signed-in browser when a post requires access.",
                   "small", MUTED, wraplength=545).pack(anchor="w", padx=17, pady=(0, 5))
        if self.advanced:
            self.advanced_frame.pack(fill="x")
        self.permission = self.button(output, "I own this media or have permission to download it.",
                                      lambda: self.authorized.set(not self.authorized.get()),
                                      role="check", align="left", selected=self.authorized.get(),
                                      height=34, font=("Segoe UI", 12))
        self.permission.pack(fill="x", padx=13, pady=(0, 7))
        footer = self.row(self.panel, pady=(0, 9))
        self.download_status = self.label(
            footer, self.download_message, "small", ERROR if self.message_error else SUCCESS,
            wraplength=400
        )
        self.download_status.pack(side="left", fill="x", expand=True)
        enqueue_label = "Queue fragments" if len(self.clips) > 1 else "Add to queue"
        self.enqueue_button = self.button(footer, enqueue_label, self.enqueue, primary=True, width=191,
                                          height=43, align="left", tail="arrow")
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

    def update_permission(self, *_):
        if hasattr(self, "permission") and self.permission.winfo_exists():
            self.permission.select(self.authorized.get())

    def invalidate_preview(self):
        rebuild = self.preview is not None or self.analyzing
        self.analysis_id += 1
        self.preview = self.thumbnail = self.selected = None
        self.video_choices = ()
        self.thumbnails.clear()
        self.clips = ()
        self.include_proxy = False
        if self.trim_editor:
            self.trim_editor.close()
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

    def paste_from_keyboard(self, _event):
        # Tk's entry binding inserts the clipboard after the widget binding runs.
        entry = self.link_entry
        before = entry.get()

        def finish_paste():
            if self.page == "Download" and self.link_entry is entry and entry.winfo_exists():
                value = entry.get()
                if value != before:
                    self.accept_pasted_link(value)

        self.after_idle(finish_paste)

    def accept_pasted_link(self, value):
        if self.url.get() != value:
            self.url.set(value)
        if parse_link(value):
            self.companion.link_received()

    def paste(self):
        try:
            value = self.clipboard_get().strip()
        except tk.TclError:
            self.download_notice("The clipboard does not contain a link.", True)
            return
        self.link_entry.delete(0, "end")
        self.link_entry.insert(0, value)
        self.accept_pasted_link(value)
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
                choices = analyze_choices(url, platform, browser, tools)
            except Exception as exc:
                self.events.put(("analysis", request, (), error_key(exc)))
                return
            self.events.put(("analysis", request, choices, ""))
            for thumbnail in dict.fromkeys(choice.thumbnail for choice in choices if choice.thumbnail):
                self.events.put(("thumbnail", request, thumbnail, fetch_thumbnail(thumbnail)))

        threading.Thread(target=work, daemon=True, name="MediaVaultAnalysis").start()

    def select_video(self, preview):
        if preview is self.preview:
            return
        if self.trim_editor:
            self.trim_editor.close()
        self.clips = ()
        self.include_proxy = False
        self.preview = preview
        self.thumbnail = self.thumbnails.get(preview.thumbnail)
        self.selected = default_format(preview.formats, *self.output_preferences())
        self.download_message = ""
        self.message_error = False
        self.show("Download", reset_scroll=False)

    def output_formats(self, source=None):
        return export_formats(self.preview.formats, self.output_preferences()[1], source or self.selected)

    def toggle_export_proxy(self):
        self.include_proxy = not self.include_proxy
        self.show("Download", reset_scroll=False)

    def select_format(self, label):
        self.selected = next(option for option in self.output_formats() if self.t(option.label) == label)
        self.show("Download", reset_scroll=False)

    def choose_destination(self):
        chosen = filedialog.askdirectory(parent=self, initialdir=self.folder)
        if chosen:
            self.folder = Path(chosen)
            self.show("Download", reset_scroll=False)

    def profile_names(self):
        manual = self.t("Manual settings")
        labels = {manual: ""}
        for key, profile in self.store.profiles.items():
            label = profile.name
            while label in labels:
                label += " ·"
            labels[label] = key
        return labels

    def output_preferences(self):
        profile = self.store.profiles.get(self.profile_key)
        return ((profile.mode, profile.quality) if profile
                else (self.settings["mode"], self.settings["quality"]))

    def apply_profile(self, key):
        self.profile_key = key
        self.settings["active_profile"] = key
        self.save_store()
        profile = self.store.profiles.get(key)
        self.folder = Path(profile.folder if profile else self.settings["folder"])
        if self.preview:
            self.selected = default_format(self.preview.formats, *self.output_preferences())
        self.show("Download", reset_scroll=False)

    def open_profile(self, profile=None, from_download=False):
        if self.profile_dialog:
            self.profile_dialog.window.lift()
            return
        mode, quality = self.output_preferences() if from_download else (self.settings["mode"], self.settings["quality"])
        if from_download and self.selected:
            mode = self.selected.mode
            if mode != "MP3" and self.selected.height:
                quality = next((value for value in (720, 1080, 2160) if value >= self.selected.height), 0)
        initial = profile or ExportProfile("", mode, quality, str(self.folder if from_download else self.settings["folder"]))
        self.profile_dialog = ProfileDialog(self, profile, initial)

    def save_profile(self, original, profile):
        profiles = self.store.profiles
        saved = profiles.copy()
        previously_active = self.profile_key
        previous_key = original.name.casefold() if original else ""
        active = self.profile_key == previous_key
        if original:
            profiles.pop(previous_key, None)
        if profile:
            profiles[profile.name.casefold()] = profile
        if self.page == "Download" or (active and original):
            self.profile_key = profile.name.casefold() if profile else ""
            self.settings["active_profile"] = self.profile_key
        if not self.save_store():
            profiles.clear()
            profiles.update(saved)
            self.profile_key = previously_active
            self.settings["active_profile"] = previously_active
            return False
        if self.page == "Download" or (active and original):
            self.folder = Path(profile.folder if profile else self.settings["folder"])
            if self.preview:
                self.selected = default_format(self.preview.formats, *self.output_preferences())
        if self.page == "Download":
            self.show("Download", reset_scroll=False)
        else:
            self.show("Settings", reset_scroll=False)
        return True

    def can_trim(self):
        duration = self.preview.duration if self.preview else None
        return (isinstance(duration, (int, float)) and math.isfinite(duration) and duration >= .10
                and any(option.mode == "MP4" for option in self.preview.formats))

    def open_trim(self):
        if self.trim_editor:
            self.trim_editor.window.lift()
            return
        if not self.can_trim():
            return
        parsed = parse_link(self.url.get())
        if not parsed:
            return
        self.trim_serial += 1
        token, preview = self.trim_serial, self.preview
        url = preview.source_url or parsed[1]
        browser, tools = self.browser, self.settings["tools"]
        requests = queue.Queue()
        worker_running = False

        def request(_editor, serial, position):
            requests.put((serial, position))
            if self.trim_editor is not None and not worker_running:
                start_worker()

        def apply(clips, format):
            self.clips = clips
            self.include_proxy = format.additional_proxy
            self.selected = replace(format, additional_proxy=False) if format.additional_proxy else format
            if self.page == "Download":
                self.show("Download", reset_scroll=False)

        def close(editor):
            if self.trim_editor is editor:
                self.trim_editor = None
            requests.put(None)

        editor = TrimEditor(self, preview.duration, self.clips, self.thumbnail, request, apply, close)
        self.trim_editor = editor
        requests.put((editor.serial, editor.cursor))
        pending_tiles = list(range(editor.tile_count))

        def work():
            latest = None

            def preview_requests():
                nonlocal latest
                while not editor.cancel.is_set():
                    if not pending_tiles and latest is None:
                        try:
                            latest = requests.get(timeout=PREVIEW_IDLE_TIMEOUT)
                        except queue.Empty:
                            return
                        if latest is None:
                            return
                    while True:
                        try:
                            newest = requests.get_nowait()
                        except queue.Empty:
                            break
                        if newest is None:
                            return
                        latest = newest
                    if latest is not None:
                        serial, position = latest
                        latest = None
                        yield position, lambda image: self.events.put(("trim-frame", token, serial, position, image, None))
                    else:
                        tile = pending_tiles.pop(0)
                        position = (tile + .5) * preview.duration / editor.tile_count
                        yield (position, lambda image: self.events.put(("trim-frame", token, 0, position, image, tile)),
                               (192, 108))

            try:
                preview_frames(url, preview, browser, tools, editor.cancel, preview_requests())
            except Cancelled:
                pass
            except Exception:
                # If extraction fails before it consumes a seek, wait for the next user gesture.
                while True:
                    try:
                        requests.get_nowait()
                    except queue.Empty:
                        break
                self.events.put(("trim-error", token))
            finally:
                self.events.put(("trim-idle", token, worker_finished))

        def worker_finished():
            nonlocal worker_running
            worker_running = False
            if not requests.empty():
                start_worker()

        def start_worker():
            nonlocal worker_running
            worker_running = True
            threading.Thread(target=work, daemon=True, name="MediaVaultPreview").start()

        def load_waveform():
            try:
                peaks = audio_waveform(url, preview, browser, tools, editor.cancel)
            except Cancelled:
                return
            except Exception:
                peaks = None
            self.events.put(("trim-waveform", token, peaks))

        start_worker()
        threading.Thread(target=load_waveform, daemon=True, name="MediaVaultWaveform").start()

    def toggle_advanced(self):
        self.advanced = not self.advanced
        panel = self.advanced_frame
        self.advanced_button.configure(tail="chevron_up" if self.advanced else "chevron")
        if self.advanced and not panel.winfo_manager():
            panel.pack_propagate(True)
            panel.pack(fill="x", before=self.permission)
            panel.update_idletasks()
            start = 1
        else:
            start = panel._reverse_widget_scaling(panel.winfo_height())
        end = sum(panel._reverse_widget_scaling(child.winfo_reqheight()) + 8
                  for child in panel.winfo_children()) if self.advanced else 1
        panel.pack_propagate(False)
        panel.configure(height=max(1, start))

        def finish():
            panel.pack_propagate(True)
            if not self.advanced:
                panel.pack_forget()

        self.motion.start(panel, "reveal", .21,
                          lambda amount: panel.configure(height=max(1, start + (end - start) * ease(amount))),
                          finish)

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
        batch = FragmentBatch(len(self.clips)) if len(self.clips) > 1 else None
        output_format = replace(self.selected, additional_proxy=True) if (
            self.selected.mode == "PRORES" and self.include_proxy
        ) else self.selected
        for index, clip in enumerate(self.clips or (None,), 1):
            job = Job(uuid4().hex, self.preview.source_url or parsed[1], self.preview, output_format, self.folder,
                      self.browser, self.settings["tools"], threading.Event(), clip=clip,
                      fragment=index if batch else None, batch=batch)
            self.jobs[job.id] = job
            self.latest_id = job.id
        notice = self.t("{count} fragments added to the queue").format(count=len(self.clips)) if batch else "Added to queue"
        self.download_notice(notice)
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
        self.companion.download_updated(job.state)

        def work():
            try:
                path = download(job, lambda state, fraction, speed:
                                self.events.put(("progress", job.id, state, fraction, speed)))
                self.events.put(("done", job.id, "Completed", path, ""))
            except Cancelled:
                self.events.put(("done", job.id, "Cancelled", None, ""))
            except Exception as exc:
                # When the shared source itself failed, let the user retry instead of making
                # the remaining fragments repeat the same download in the background.
                source_failed = job.batch is not None and job.batch.source is None
                self.events.put(("done", job.id, "Failed", None, error_key(exc), source_failed))

        threading.Thread(target=work, daemon=True, name="MediaVaultDownload").start()

    def show_queue(self):
        self.heading("Queue", "Track and manage downloads for this session.")
        if not self.jobs:
            self.empty("No downloads in the queue.")
        cards = {}
        for job in reversed(tuple(self.jobs.values())):
            if job.batch and job.batch in cards:
                card = cards[job.batch]
            else:
                card = self.card()
                if job.batch:
                    cards[job.batch] = card
                    header = self.row(card, pady=(11, 2))
                    self.label(header, clipped(job.preview.title, 64), "heading", translate=False).pack(side="left")
                    caption = self.t("{count} fragments · shared source").format(count=job.batch.total)
                    self.label(header, caption, "small", color=COBALT, translate=False).pack(side="right", padx=(6, 0))
            row = self.row(card, pady=9 if job.batch else 13)
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=(0, 14))
            if not job.batch:
                self.label(info, clipped(job.preview.title, 64), "heading", translate=False).pack(anchor="w")
            span = f"  ·  {timecode(job.clip.start)}–{timecode(job.clip.end)}" if job.clip else ""
            if job.fragment is not None:
                self.label(info, f"{self.t('Fragment')} {job.fragment:02d}{span}", "mono", TEXT,
                           translate=False).pack(anchor="w")
                span = ""
            label = self.t(job.format.label)
            if job.format.additional_proxy:
                label += " + " + self.t("H.264 proxy")
            container = f" · {job.format.extension.upper()}" if job.format.mode in ("PRORES", "PROXY") else ""
            self.label(info, f"{job.preview.platform}  ·  {label}{container}{span}", "mono", MUTED,
                       translate=False, wraplength=480).pack(anchor="w")
            status = self.label(info, "", "mono", MUTED, wraplength=460)
            status.pack(anchor="w", pady=(3, 0))
            pro = job.batch or job.format.mode in ("PRORES", "PROXY")
            bar = Progress(info, self.motion, height=5, progress_color=COBALT if pro else ACCENT, fg_color=ELEVATED)
            bar.pack(fill="x", pady=(7, 0))
            bar.set(job.progress or 0)
            action = self.button(row, "Cancel", lambda j=job: self.job_action(j), width=111)
            action.pack(side="right")
            handoff = self.file_action(row, lambda j=job: j.output)
            proxy_handoff = self.file_action(row, lambda j=job: j.proxy_output, proxy=True) if job.format.additional_proxy else None
            self.queue_widgets[job.id] = (status, bar, action, handoff, proxy_handoff)
            self.update_job(job)

    def job_caption(self, job):
        caption = self.t(job.state)
        if job.batch and job.state == "Pending" and job.batch.source is not None:
            caption = self.t("Source ready")
        if job.progress is not None and job.state in ACTIVE:
            caption += f"  ·  {job.progress:.0%}"
        if job.speed and job.state in ("Downloading", FETCHING_SOURCE):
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
        status, bar, action, handoff, proxy_handoff = self.queue_widgets[job.id]
        caption = self.job_caption(job)
        status.configure(text=caption, text_color=ERROR if job.state == "Failed" else
                         SUCCESS if job.state == "Completed" else MUTED)
        if job.progress is None and job.state in ACTIVE:
            if bar.cget("mode") != "indeterminate":
                bar.configure(mode="indeterminate")
                if self.settings["motion"]:
                    bar.start()
        else:
            bar.stop()
            bar.configure(mode="determinate")
            bar.glide(job.progress or 0)
        label = "Open folder" if job.state == "Completed" else (
            "Retry" if job.state in {"Failed", "Cancelled"} else "Cancel"
        )
        action.configure(text=self.t(label), state="disabled" if job.state == "Cancelling" else "normal")
        for button, output in ((handoff, job.output), (proxy_handoff, job.proxy_output)):
            if button is None:
                continue
            if job.state == "Completed" and output:
                if not button.winfo_manager():
                    button.pack(side="right", padx=(0, 6))
                    if self.settings["motion"]:
                        button.hover = .85
                        button.animate("hover", 0, .54)
            else:
                button.pack_forget()

    def release_batch(self, batch):
        if batch and not any(job.batch is batch and job.state in ACTIVE | {"Pending"} for job in self.jobs.values()):
            try:
                batch.close()
            except OSError:
                self.alert("Could not remove the temporary source.", ERROR)

    def job_action(self, job):
        if job.state == "Completed":
            self.open_folder(job.output.parent)
        elif job.state in {"Failed", "Cancelled"}:
            job.cancel.clear()
            job.proxy_output = None
            job.state, job.error, job.progress, job.speed = "Pending", "", None, 0
            self.run_next()
        elif job.state == "Pending":
            job.state = "Cancelled"
        elif job.state in ACTIVE:
            job.cancel.set()
            job.state = "Cancelling"
            self.companion.download_updated(job.state)
        self.update_job(job)
        self.release_batch(job.batch)
        self.refresh_nav()

    def empty(self, message, parent=None):
        self.label(self.card(parent), message, "body", MUTED).pack(anchor="w", padx=18, pady=22)

    def show_library(self):
        self.heading("Library", "Browse files downloaded with MediaVault.")
        row = self.row(self.card(), pady=12)
        entry = self.entry(row, "Search by title or filename")
        if self.search.get():
            entry.insert(0, self.search.get())
        entry.bind("<KeyRelease>", lambda _: self.search.set(entry.get()))
        entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        values = ["All formats", "MP4", "MP3", "ProRes", "Proxy"]
        self.library_filters = self.segments(row, values, self.filter, self.set_filter)
        self.library_rows = ctk.CTkFrame(self.panel, fg_color="transparent")
        self.library_rows.pack(fill="x")
        self.render_library()

    def file_action(self, parent, get_path, proxy=False):
        if os.name != "nt":
            return None

        def copy_path():
            path = get_path()
            if path and path.is_file():
                self.clipboard_clear()
                self.clipboard_append(str(path))
                self.alert("File path copied")
            else:
                self.alert("File missing", ERROR)

        def drag():
            path = get_path()
            if not path or not path.is_file():
                self.alert("File missing", ERROR)
                return
            try:
                handle = ctypes.windll.user32.GetAncestor(self.winfo_id(), 2)
                drag_file(path, handle)
            except OSError:
                self.alert("Could not drag the file. Open its folder instead.", ERROR)

        return self.button(parent, "Proxy" if proxy else "Drag file", copy_path, width=86 if proxy else 113,
                           icon="drag", drag=drag, hint=self.t("Drag proxy into your editor. Click to copy its path." if proxy
                                                                else "Drag into your editor. Click to copy the file path."))

    def set_filter(self, value):
        self.filter = value
        for key, action in self.library_filters.items():
            action.select(key == value)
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
            mode = {"ProRes": "PRORES", "Proxy": "PROXY"}.get(self.filter, self.filter)
            if mode != "All formats" and mode != item["mode"]:
                continue
            if query not in (item["title"] + " " + path.name).casefold():
                continue
            count += 1
            row = self.row(self.card(self.library_rows), pady=11)
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True)
            self.label(info, clipped(item["title"], 64), "heading", translate=False).pack(anchor="w")
            format_label = self.t(EXPORT_LABELS.get(item["mode"], item["mode"]))
            sub = f'{format_label}  ·  {item["platform"]}  ·  {private_folder(path.parent)}'
            if not path.is_file():
                sub += "  ·  " + self.t("File missing")
            self.label(info, clipped(sub, 70), "mono", MUTED, translate=False).pack(anchor="w")
            self.button(row, "Open folder", lambda p=path.parent: self.open_folder(p),
                        width=143, icon="folder").pack(side="right")
            if path.is_file():
                handoff = self.file_action(row, lambda p=path: p)
                if handoff:
                    handoff.pack(side="right", padx=(0, 6))
        if not count:
            self.empty("No files match your search." if self.store.library else "No downloaded files yet.",
                       self.library_rows)

    def setting_row(self, card, key):
        row = self.row(card, pady=(0, 9))
        self.label(row, key, "body").pack(side="left")
        return row

    def segments(self, row, values, selected, command):
        tray = ctk.CTkFrame(row, fg_color=ELEVATED, corner_radius=10)
        tray.pack(side="right")
        actions = {}
        for value in values:
            title = self.t(value)
            action = self.button(tray, value, lambda choice=value: command(choice),
                                 role="segment", width=max(56, len(title) * 7 + 20), height=32,
                                 selected=value == selected, font=("Segoe UI", 12, "bold"))
            action.pack(side="left", padx=2, pady=2)
            actions[value] = action
        return actions

    def setting_toggle(self, row, key):
        toggle = self.button(row, "", None, width=52, height=31, role="toggle",
                             selected=self.settings[key])

        def change():
            self.set_setting(key, not self.settings[key])
            toggle.select(self.settings[key])

        toggle.configure(command=change)
        toggle.pack(side="right")

    def show_settings(self):
        self.heading("Settings", "Set your defaults and check the media engine.")
        appearance = self.card()
        self.label(appearance, "Appearance", "heading").pack(anchor="w", padx=17, pady=12)
        self.theme_choices = self.segments(self.setting_row(appearance, "Theme"), ("Dark", "Light"),
                                           self.settings["theme"].title(),
                                           lambda value: self.set_setting("theme", value.lower()))
        self.setting_toggle(self.setting_row(appearance, "Interface animations"), "motion")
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
        self.setting_toggle(self.setting_row(card, "Completion notifications"), "notifications")
        profiles = self.card()
        header = self.row(profiles, pady=10)
        self.label(header, "Export profiles", "heading").pack(side="left")
        self.button(header, "New profile", self.open_profile, width=126).pack(side="right")
        for profile in self.store.profiles.values():
            row = self.row(profiles, pady=(0, 8))
            summary = ctk.CTkFrame(row, fg_color="transparent")
            summary.pack(side="left", fill="x", expand=True)
            self.label(summary, profile.name, "heading", translate=False).pack(anchor="w")
            quality = {0: self.t("Best available"), 2160: "4K", 1080: "1080p", 720: "720p"}
            video = f"  ·  {quality[profile.quality]}" if profile.mode != "MP3" else ""
            caption = f"{self.t(EXPORT_LABELS[profile.mode])}{video}  ·  {private_folder(Path(profile.folder))}"
            self.label(summary, clipped(caption, 64), "mono", MUTED, translate=False).pack(anchor="w")
            self.button(row, "Edit", lambda p=profile: self.open_profile(p), width=80).pack(side="right")
        companion = self.card()
        self.label(companion, "MediaVault companion", "heading").pack(anchor="w", padx=17, pady=12)
        modes = {self.t(label): mode for label, mode in Companion.MODES.items()}
        self.menu(self.setting_row(companion, "Display"), list(modes),
                  next(label for label, mode in modes.items() if mode == self.settings["companion"]),
                  lambda label: self.set_setting("companion", modes[label])).pack(side="right")
        if self.settings["companion"] != "hidden":
            actions = self.row(companion, pady=(0, 12))
            if self.settings["companion"] == "animated":
                self.button(actions, "Dance", lambda: self.companion.play("dance")).pack(side="left", padx=(0, 8))
            self.button(actions, "Invite Veyr", lambda: self.companion.play("visit")).pack(side="left", padx=(0, 8))
            self.button(actions, "Play the motto", lambda: self.companion.play("motto"), width=124).pack(side="left")
        tools = self.card()
        header = self.row(tools, pady=10)
        self.label(header, "Media engine", "heading").pack(side="left")
        self.button(header, "Refresh", self.check_tools, width=119, icon="refresh").pack(side="right")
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
        if key == "theme":
            self.apply_theme()
            return
        if key in ("motion", "notifications"):
            return
        if key == "folder" and not self.profile_key:
            self.folder = Path(self.settings[key])
        elif key == "tools":
            self.tool_check += 1
            self.tool_versions = {}
            self.invalidate_preview()
        elif key == "companion":
            self.companion.set_mode(self.settings[key])
        elif key == "language":
            self.companion.refresh_language()
            self.apply_theme()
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

    def show_support(self):
        self.heading(SUPPORT_PAGE, "Your support helps me maintain MediaVault and build more free tools.")
        card = self.card()
        self.label(card, "Contribute on Ko-fi", "heading").pack(anchor="w", padx=17, pady=(15, 0))
        self.label(card, "Support is optional. Every feature is available for free.",
                   "body", MUTED).pack(anchor="w", padx=17, pady=(3, 0))
        row = self.row(card, pady=(12, 15))
        self.button(row, "Support on Ko-fi", self.open_support, width=192, icon="heart", icon_color=SUPPORT_RED,
                    tail="external", align="left", hint=self.t("Opens Ko-fi in your browser")).pack(side="left")

    def open_support(self):
        try:
            if SUPPORT_URL and webbrowser.open(SUPPORT_URL, new=2):
                return
        except (OSError, webbrowser.Error):
            pass
        self.alert("Could not open Ko-fi in your browser.", ERROR)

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
        toast = ctk.CTkFrame(self, fg_color=SURFACE, corner_radius=12, border_width=1, border_color=BORDER)
        text = self.label(toast, message, "body", color, wraplength=320)
        text.pack(side="left", padx=(15, 5), pady=8)
        self.button(toast, "", lambda: dismiss(), role="plain", icon="close",
                    width=34, height=32).pack(side="right", padx=(0, 6), pady=4)
        self.toast = toast

        def dismiss():
            if self.toast is toast:
                self.toast = None
                self.motion.start(toast, "slide", .16,
                                  lambda a: toast.place(relx=.98, y=18-round(60*ease(a)), anchor="ne"),
                                  toast.destroy)

        self.motion.start(toast, "slide", .24,
                          lambda a: toast.place(relx=.98, y=-55+round(73*ease(a)), anchor="ne"))
        self.after(4200, dismiss)

    def poll(self):
        while True:
            try:
                kind, identifier, *payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind in {"analysis", "thumbnail"} and identifier == self.analysis_id:
                if kind == "analysis":
                    self.video_choices, self.download_message = payload
                    self.preview = self.video_choices[0] if self.video_choices else None
                    self.message_error = bool(self.download_message)
                    self.analyzing = False
                    if self.download_message == X_GUEST_DENIED:
                        self.advanced = True
                    if self.preview:
                        self.selected = default_format(self.preview.formats, *self.output_preferences())
                else:
                    url, thumbnail = payload
                    self.thumbnails[url] = thumbnail
                    if not self.preview or self.preview.thumbnail != url:
                        continue
                    self.thumbnail = thumbnail
                if self.page == "Download":
                    self.show("Download", reset_scroll=False)
            elif kind == "progress":
                job = self.jobs[identifier]
                if job.state != "Cancelling":
                    job.state, job.progress, job.speed = payload
                    if identifier == self.active_id:
                        self.companion.download_updated(companion_stage(job.state), job.progress)
                    self.update_job(job)
                    if job.batch and job.state == EXPORTING:
                        for item in self.jobs.values():
                            if item.batch is job.batch and item.state == "Pending":
                                self.update_job(item)
            elif kind == "done":
                self.finish_job(self.jobs[identifier], *payload)
                if self.closing:
                    self.destroy()
                    return
            elif kind == "tools" and identifier == self.tool_check:
                self.tool_versions = payload[0]
                if self.page == "Settings":
                    self.update_tools()
            elif kind in ("trim-frame", "trim-error", "trim-idle", "trim-waveform") and identifier == self.trim_serial and self.trim_editor:
                editor = self.trim_editor
                if kind == "trim-frame":
                    editor.frame_ready(*payload)
                elif kind == "trim-error":
                    editor.preview_failed()
                elif kind == "trim-waveform":
                    editor.waveform_ready(payload[0])
                else:
                    payload[0]()
        self.after(25 if self.trim_editor else 70, self.poll)

    def finish_job(self, job, state, path, error, source_failed=False):
        job.state, job.output, job.error = state, path, error
        job.progress, job.speed = (1.0 if path else None), 0
        self.companion.download_updated(state)
        if state == "Completed" and path is not None and not self.closing:
            self.companion.download_completed()
        if path:
            try:
                self.store.record(job.preview.title, path, job.preview.platform, job.format.mode)
                if job.proxy_output:
                    self.store.record(job.preview.title, job.proxy_output, job.preview.platform, "PROXY")
                if self.settings["notifications"]:
                    self.alert("Completed")
            except OSError:
                self.alert("Could not save your local settings or history.", ERROR)
            if self.page == "Library":
                self.render_library()
        self.update_job(job)
        if source_failed:
            for other in self.jobs.values():
                if other.batch is job.batch and other.state == "Pending":
                    other.state, other.error = "Failed", error
                    self.update_job(other)
        self.active_id = None
        self.release_batch(job.batch)
        self.run_next()
        self.refresh_download_job()
        if self.active_id:
            self.update_job(self.jobs[self.active_id])
        self.refresh_nav()

    def destroy(self):
        if hasattr(self, "jobs"):
            for batch in {job.batch for job in self.jobs.values() if job.batch}:
                self.release_batch(batch)
        if getattr(self, "trim_editor", None):
            self.trim_editor.close()
        if getattr(self, "profile_dialog", None):
            self.profile_dialog.close()
        if hasattr(self, "popup"):
            self.popup.close()
        if hasattr(self, "companion"):
            self.companion.stop()
        if hasattr(self, "motion"):
            self.motion.stop()
        super().destroy()

    def confirm_close(self):
        if self.close_dialog is not None:
            self.close_dialog.lift()
            return
        dialog = ctk.CTkToplevel(self, fg_color=SURFACE)
        dialog.withdraw()
        dialog.title(self.t("Close MediaVault?"))
        dialog.transient(self)
        dialog.resizable(False, False)
        self.close_dialog = dialog
        self.label(dialog, "Close MediaVault?", "heading").pack(anchor="w", padx=22, pady=(18, 5))
        self.label(dialog, "Closing cancels pending work. Active processing may take a moment to stop.",
                   "body", MUTED, wraplength=355).pack(anchor="w", padx=22)
        actions = self.row(dialog, pady=(16, 16))

        def finish(confirmed=False):
            self.close_dialog = None
            dialog.grab_release()
            dialog.destroy()
            if confirmed:
                self.finish_close()

        self.button(actions, "Close MediaVault", lambda: finish(True), width=146, primary=True).pack(side="right")
        stay = self.button(actions, "Keep open", finish)
        stay.pack(side="right", padx=(0, 7))
        dialog.protocol("WM_DELETE_WINDOW", finish)
        dialog.bind("<Escape>", lambda _: finish())
        dialog.update_idletasks()
        scale = dialog._get_window_scaling()
        width, height = round(dialog.winfo_reqwidth() / scale), round(dialog.winfo_reqheight() / scale)
        left = self.winfo_rootx() + (self.winfo_width() - dialog.winfo_reqwidth()) // 2
        top = self.winfo_rooty() + (self.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"{width}x{height}+{max(0,left)}+{max(0,top)}")
        dialog.deiconify()
        dialog.grab_set()
        stay.canvas.focus_force()
        window_theme(dialog)

    def close(self):
        if self.closing:
            return
        pending = any(job.state == "Pending" for job in self.jobs.values())
        if self.active_id or pending:
            self.confirm_close()
        else:
            self.finish_close()

    def finish_close(self):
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

        required = ("assets/MediaVault.ico", "assets/mediavault-mark.png", MASCOT, VEYR, "LICENSE",
                    "third-party-licenses/Python-LICENSE.txt")
        raise SystemExit(0 if all(resource(name).is_file() for name in required) else 1)
    main()
