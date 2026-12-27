"""Cut workspace. Only the Tk thread paints the timeline and inspector."""

import math
import threading
import tkinter as tk
from collections import OrderedDict
from dataclasses import replace

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageOps, ImageTk

from core import ClipRange, PROXY_EDGE, editing_bitrates, export_resolution, parse_timecode, timecode
from interface import BG, BORDER, COBALT, ERROR, MUTED, TEXT, blend, ease, rounded, tone, window_theme


PANEL = ("#FBFAF8", "#15161A")
MONITOR = ("#292D38", "#0C0D10")
TRACK = ("#E7EAF2", "#101218")
BLUE = ("#2747D5", "#7795FF")
WAVE = ("#5B70A1", "#536891")
MAX_FRAGMENTS = 24


class Timeline(ctk.CTkFrame):
    def __init__(self, master, editor):
        super().__init__(master, height=138, fg_color=PANEL, corner_radius=9)
        self.editor = editor
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, takefocus=1)
        self.canvas.place(relwidth=1, relheight=1)
        self.zoom = 1
        self.offset = 0.0
        self.grabbed = None
        self.pan_origin = None
        self.key_handle = "start"
        self.pending_draw = None
        self.background_key = None
        self.background_photo = None
        for event, callback in {
            "<Configure>": self.draw,
            "<ButtonPress-1>": self.down, "<B1-Motion>": self.move, "<ButtonRelease-1>": self.up,
            "<MouseWheel>": self.scroll, "<Button-4>": self.scroll, "<Button-5>": self.scroll,
            "<ButtonPress-2>": self.begin_pan, "<B2-Motion>": self.drag_pan,
            "<ButtonPress-3>": self.begin_pan, "<B3-Motion>": self.drag_pan,
            "<Left>": lambda event: self.nudge(event, -1), "<Right>": lambda event: self.nudge(event, 1),
            "<Up>": lambda _: self.choose_end("start"), "<Down>": lambda _: self.choose_end("end"),
            "<FocusIn>": self.draw, "<FocusOut>": self.draw,
        }.items():
            self.canvas.bind(event, callback)

    @property
    def span(self):
        return self.editor.duration / self.zoom

    def endpoints(self):
        inset = round(15 * self._get_widget_scaling())
        return inset, max(inset + 1, self.canvas.winfo_width() - inset)

    def x_for(self, seconds):
        left, right = self.endpoints()
        return left + (seconds - self.offset) / self.span * (right - left)

    def fraction_at(self, x):
        left, right = self.endpoints()
        return max(0.0, min(1.0, (x - left) / (right - left)))

    def set_offset(self, seconds):
        self.offset = min(max(0.0, seconds), max(0.0, self.editor.duration - self.span))
        self.draw()

    def set_zoom(self, zoom, anchor=None):
        zoom = min(32, max(1, zoom))
        if zoom == self.zoom:
            return
        fraction = self.fraction_at(self.x_for(self.editor.cursor)) if anchor is None else anchor
        point = self.offset + self.span * fraction if anchor is not None else self.editor.cursor
        self.zoom = zoom
        self.set_offset(point - self.span * fraction)
        self.editor.zoom_changed()

    def scroll(self, event):
        forward = event.num == 4 or event.delta > 0
        if event.state & 1:
            self.set_offset(self.offset + self.span * (-.22 if forward else .22))
        else:
            self.set_zoom(self.zoom * (2 if forward else .5), self.fraction_at(event.x))
        return "break"

    def begin_pan(self, event):
        self.pan_origin = event.x, self.offset

    def drag_pan(self, event):
        if self.pan_origin:
            x, offset = self.pan_origin
            left, right = self.endpoints()
            self.set_offset(offset + (x - event.x) * self.span / (right - left))

    def reveal(self, seconds):
        if not self.offset <= seconds <= self.offset + self.span:
            self.set_offset(seconds - self.span * .45)

    def choose_end(self, handle):
        self.key_handle = handle
        self.editor.move("cursor", getattr(self.editor, handle))
        self.draw()
        return "break"

    def nudge(self, event, direction):
        fps = self.editor.format.source.fps
        step = 1 / fps if fps else .04
        handle = self.key_handle if event.state & 4 else "cursor"
        self.editor.move(handle, getattr(self.editor, handle) + direction * step * (10 if event.state & 1 else 1))
        return "break"

    def down(self, event):
        self.canvas.focus_set()
        scale = self._get_widget_scaling()
        position = self.offset + self.span * self.fraction_at(event.x)
        if event.y >= 120 * scale:
            self.set_offset(self.editor.duration * self.fraction_at(event.x) - self.span / 2)
            return
        start, end = self.x_for(self.editor.start), self.x_for(self.editor.end)
        handle = "start" if abs(event.x - start) <= abs(event.x - end) else "end"
        target = self.x_for(getattr(self.editor, handle))
        if self.endpoints()[0] <= target <= self.endpoints()[1] and abs(event.x - target) <= 11 * scale:
            self.key_handle = self.grabbed = handle
        else:
            self.grabbed = "cursor"
            for index in reversed(range(len(self.editor.fragments))):
                clip = self.editor.fragments[index]
                if clip.start <= position <= clip.end:
                    if index != self.editor.active:
                        self.editor.select_fragment(index, seek=False)
                    break
        self.move(event)

    def move(self, event):
        if self.grabbed:
            self.editor.move(self.grabbed, self.offset + self.span * self.fraction_at(event.x))

    def up(self, event):
        if self.grabbed:
            self.move(event)
            self.grabbed = None
            self.editor.seek_now()
            self.draw()

    def draw(self, _event=None):
        if hasattr(self, "canvas") and self.pending_draw is None:
            self.pending_draw = self.after(16, self.paint)

    def draw_background(self, width, scale):
        height = round(scale * 97)
        image = Image.new("RGB", (width, height), tone(TRACK))
        draw = ImageDraw.Draw(image)
        strip = round(scale * 42)
        tile_span = self.editor.duration / self.editor.tile_count
        for index in range(self.editor.tile_count):
            start = round((index * tile_span - self.offset) / self.span * width)
            end = round(((index + 1) * tile_span - self.offset) / self.span * width)
            left, right = max(0, start), min(width, end)
            if left >= right:
                continue
            frame = self.editor.filmstrip.get(index)
            if frame is None:
                draw.rectangle((left, 0, right - 1, strip), fill=blend(tone(TRACK), tone(BORDER), .26 + .1 * (index % 2)))
            else:
                # Keep the crops bounded at high zoom, where a tile can extend off both sides.
                tile = ImageOps.fit(frame, (right - left, strip), Image.Resampling.BILINEAR)
                tile = Image.blend(tile, Image.new("RGB", tile.size, tone(TRACK)), .22)
                image.paste(tile, (left, 0))
            if left:
                draw.line((left, 0, left, strip), fill=tone(TRACK))
        center = round(72 * scale)
        draw.line((0, center, width, center), fill=blend(tone(TRACK), tone(WAVE), .32))
        peaks = self.editor.waveform
        if peaks:
            begin = len(peaks) * self.offset / self.editor.duration
            length = len(peaks) / self.zoom
            peak = max(peaks)
            ink = tone(WAVE)
            if peak:
                stride = max(2, round(scale * 2))
                for x in range(0, width, stride):
                    lo = min(len(peaks) - 1, int(begin + length * x / width))
                    hi = min(len(peaks), max(lo + 1, math.ceil(begin + length * (x + stride) / width)))
                    half = round(19 * scale * (max(peaks[lo:hi]) / peak) ** .65)
                    draw.line((x, center - half, x, center + half), fill=ink)
        return ImageTk.PhotoImage(image, master=self.canvas)

    def paint(self):
        self.pending_draw = None
        c = self.canvas
        left, right = self.endpoints()
        width = right - left
        if width < 24:
            return
        scale = self._get_widget_scaling()
        c.configure(bg=tone(PANEL))
        key = (width, scale, self.offset, self.zoom, len(self.editor.filmstrip),
               id(self.editor.waveform), tone(PANEL))
        if key != self.background_key:
            self.background_key = key
            self.background_photo = self.draw_background(width, scale)
            c.delete("tracks")
            c.create_image(left, round(21 * scale), image=self.background_photo, anchor="nw", tags="tracks")
        c.delete("overlay")
        c.create_rectangle(left, 120 * scale, right, 132 * scale, fill=tone(TRACK), outline="", tags="overlay")

        def line(*coords, **options):
            c.create_line(*coords, tags="overlay", **options)

        def label(x, y, text, color, anchor="center"):
            c.create_text(x, y, text=text, fill=color, anchor=anchor,
                          font=("Consolas", -max(1, round(10 * scale))), tags="overlay")

        last_tick = 5 if self.span >= 5 else 4
        for index in range(last_tick + 1):
            ratio = index / last_tick
            seconds = self.offset + self.span * ratio
            x = left + width * ratio
            stamp = timecode(seconds)
            label(x, 10 * scale, stamp[:-4] if self.span >= 25 else stamp[:-2], tone(MUTED),
                  "w" if index == 0 else "e" if index == last_tick else "center")
            line(x, 17 * scale, x, 20 * scale, fill=tone(BORDER))

        if self.editor.wave_message:
            label((left + right) / 2, 94 * scale, self.editor.app.t(self.editor.wave_message), tone(MUTED))
        overview_width = width * self.span / self.editor.duration
        anchor = left + width * self.offset / self.editor.duration
        c.create_rectangle(anchor, 121 * scale, anchor + overview_width, 131 * scale,
                           fill=blend(tone(TRACK), tone(COBALT), .32), outline=tone(WAVE), tags="overlay")
        for index, clip in enumerate(self.editor.fragments):
            a, b = max(left, self.x_for(clip.start)), min(right, self.x_for(clip.end))
            if b <= a:
                continue
            active = index == self.editor.active
            color = tone(BLUE) if active else tone(WAVE)
            c.create_rectangle(a, 21 * scale, b, 118 * scale, outline=color,
                               width=max(1, round(scale * (2 if active else 1))), tags="overlay")
            if b - a > 32 * scale:
                c.create_rectangle(a, 105 * scale, a + 25 * scale, 118 * scale,
                                   fill=tone(COBALT) if active else tone(TRACK), outline="", tags="overlay")
                label(a + 12 * scale, 112 * scale, f"{index + 1:02d}", "#FFFFFF" if active else tone(TEXT))
            if active:
                for x in (self.x_for(clip.start), self.x_for(clip.end)):
                    if left <= x <= right:
                        c.create_rectangle(x - 3 * scale, 24 * scale, x + 3 * scale, 116 * scale,
                                           fill=tone(BLUE), outline="", tags="overlay")
        cursor = self.x_for(self.editor.cursor)
        if left <= cursor <= right:
            line(cursor, 18 * scale, cursor, 119 * scale, fill=tone(BLUE), width=max(1, round(1.5 * scale)))
            c.create_polygon(cursor - 4 * scale, 18 * scale, cursor + 4 * scale, 18 * scale,
                             cursor, 24 * scale, fill=tone(BLUE), tags="overlay")

    def _set_appearance_mode(self, mode):
        super()._set_appearance_mode(mode)
        self.draw()

    def destroy(self):
        if self.pending_draw is not None:
            self.after_cancel(self.pending_draw)
        super().destroy()


class MediaInspector(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=PANEL, border_color=BORDER, border_width=1, corner_radius=12)
        self.app = app
        self.grid_columnconfigure((1, 2), weight=1, uniform="reads")
        app.label(self, "Media inspector", "heading").grid(row=0, column=0, columnspan=3,
                                                             padx=13, pady=(6, 2), sticky="w")
        for column, heading in enumerate(("Source", "Export"), 1):
            app.label(self, heading, "small", BLUE, height=19).grid(row=1, column=column, padx=(3, 5), sticky="w")
        self.values = []
        for row, name in enumerate(("Container", "Resolution", "Frame rate", "Video codec", "Audio codec",
                                    "Bitrate", "Estimated size", "Export action"), 2):
            app.label(self, name, "small", MUTED, height=20).grid(row=row, column=0, padx=(13, 6), sticky="w")
            cells = []
            for column in (1, 2):
                cell = app.label(self, "—", "mono", TEXT, translate=False, height=20)
                cell.grid(row=row, column=column, padx=(3, 5), sticky="w")
                cells.append(cell)
            self.values.append(cells)
        self.details = app.label(self, "", "small", BLUE, translate=False, height=20, wraplength=265)
        self.details.grid(row=10, column=0, columnspan=3, padx=13, pady=(0, 3), sticky="w")
        self.grid_rowconfigure(11, minsize=5, weight=1)

    def refresh(self, format, duration, cut, count=1):
        stream = format.source
        t = self.app.t

        def codec(value):
            for prefix, name in (("avc1", "H.264"), ("avc3", "H.264"), ("h264", "H.264"),
                                 ("hvc1", "HEVC"), ("hev1", "HEVC"), ("hevc", "HEVC"),
                                 ("av01", "AV1"), ("vp09", "VP9"), ("mp4a", "AAC")):
                if value.startswith(prefix):
                    return name
            return "—" if value in ("", "none") else value.split(".")[0].upper()[:12]

        def size(bitrate):
            return f"≈ {bitrate * duration / 8000:.2f} MB" if bitrate else "—"

        video, audio = codec(stream.video), codec(stream.audio)
        if stream.channels and stream.audio != "none":
            audio += f" · {stream.channels} ch"
        resolution = f"{stream.width}×{stream.height}" if stream.width and stream.height else "—"
        fps = f"{stream.fps:g} fps" if stream.fps else "—"
        bitrate = f"{stream.bitrate:,.0f} kb/s" if stream.bitrate else "—"
        details = ""
        if format.mode == "MP3":
            target = ("MP3", "—", "—", "—", "MP3", "320 kb/s", size(320), t("Encode audio"))
        elif format.mode in ("PRORES", "PROXY"):
            width, height = export_resolution(format)
            output_res = f"{width}×{height}" if width and height else "—"
            video_rate, audio_rate = editing_bitrates(format)
            if format.mode == "PRORES":
                pcm = t("PCM · 24-bit") if stream.audio else t("PCM if present")
                if stream.audio == "none":
                    pcm = "—"
                rate = f"≈ {video_rate / 1000:.1f} Mb/s" if video_rate else "—"
                details = "4:2:2 · 10-bit"
                if pcm != "—":
                    details += "  /  PCM 48 kHz"
                combined = video_rate + audio_rate
                if format.additional_proxy:
                    details = t("ProRes + H.264 proxy")
                    proxy_video, proxy_audio = editing_bitrates(replace(format, mode="PROXY"))
                    combined += proxy_video + proxy_audio
                target = ("MOV + MP4" if format.additional_proxy else "MOV", output_res, fps, "ProRes 422 LT", pcm, rate,
                          size(combined) if video_rate else "—", t("Encode video"))
            else:
                aac = "AAC · 48 kHz" if stream.audio else t("AAC if present")
                if stream.audio == "none":
                    aac = "—"
                details = t("Up to {pixels} px on the long edge").format(pixels=PROXY_EDGE)
                target = ("MP4", output_res, fps, "H.264", aac, f"{video_rate / 1000:g} Mb/s {t('limit')}",
                          size(video_rate + audio_rate), t("Encode proxy"))
        elif cut:
            output_res = f"{stream.width + stream.width % 2}×{stream.height + stream.height % 2}" if stream.width and stream.height else "—"
            target = ("MP4", output_res, fps, "H.264", t("AAC if present"), "CRF 18", "—", t("Encode clip"))
        else:
            target = ("MP4", resolution, fps, video, audio, bitrate, size(stream.bitrate), t("Copy streams"))
        source = (stream.container.upper() or "—", resolution, fps, video, audio, bitrate, size(stream.bitrate), "—")
        for cells, values in zip(self.values, zip(source, target)):
            for cell, value in zip(cells, values):
                cell.configure(text=value)
        if count > 1 and not details:
            count_text = t("{count} fragments · shared source").format(count=count)
            details = count_text
        self.details.configure(text=details)
        if details:
            self.details.grid()
        else:
            self.details.grid_remove()


class TrimEditor:
    tile_count = 8

    def __init__(self, app, duration, clips, thumbnail, request, apply, on_close):
        self.app, self.duration = app, duration
        self.request, self.apply, self.on_close = request, apply, on_close
        self.cancel = threading.Event()
        self.formats = {app.t(option.label): option for option in app.output_formats()}
        self.format = app.selected or next(iter(self.formats.values()))
        self.include_proxy = app.include_proxy
        self.fragments = list(clips) or [ClipRange(0.0, duration)]
        self.active = 0
        self.cursor = self.start
        self.frame, self.filmstrip, self.cache = None, {}, OrderedDict()
        self.waveform = ()
        self.wave_message = "Analyzing audio…"
        self.frame_image = None
        self.requested = None
        self.serial = 0
        self.timer = None
        self.inspector_timer = None
        self.window = ctk.CTkToplevel(app, fg_color=BG)
        self.window.title(app.t("Cut workspace"))
        self.window.transient(app)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _: self.close())
        self.window.withdraw()
        self.window.update_idletasks()
        scale = self.window._get_window_scaling()
        width = min(1000, int(self.window.winfo_screenwidth() / scale) - 32)
        height = min(688, int(self.window.winfo_screenheight() / scale) - 68)
        x = max(0, min(app.winfo_rootx() + round((app.winfo_width() - width * scale) / 2),
                       self.window.winfo_screenwidth() - round(width * scale) - 12))
        y = max(0, min(app.winfo_rooty() + round((app.winfo_height() - height * scale) / 2),
                       self.window.winfo_screenheight() - round(height * scale) - 60))
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self.window.minsize(min(850, width), min(595, height))
        self.monitor_width = min(610, width - 392)

        header = ctk.CTkFrame(self.window, fg_color="transparent")
        header.pack(fill="x", padx=19, pady=(9, 5))
        app.label(header, "Cut workspace", "title").pack(side="left", padx=(0, 15))
        title = " ".join(app.preview.title.split())
        if len(title) > 45:
            title = title[:44] + "…"
        app.label(header, title, "small", MUTED, translate=False).pack(side="left")
        self.length = app.label(header, "", "mono", BLUE, translate=False)
        self.length.pack(side="right")

        top = ctk.CTkFrame(self.window, fg_color="transparent")
        top.pack(fill="both", expand=True, padx=19)
        self.inspector = MediaInspector(top, app)
        self.inspector.pack(side="right", fill="y", padx=(12, 0))
        self.monitor = ctk.CTkFrame(top, fg_color=MONITOR, corner_radius=12, border_width=1, border_color=BORDER)
        self.monitor.pack(side="left", fill="both", expand=True)
        self.monitor.pack_propagate(False)
        self.screen = app.label(self.monitor, "", color=("#ECEEF7", "#ECEEF7"))
        self.screen.place(relx=.5, rely=.5, anchor="center")
        self.monitor.bind("<Configure>", self.resize_monitor)
        self.preview_status = app.label(self.monitor, "", "mono", MUTED, translate=False,
                                        fg_color=PANEL, corner_radius=6, padx=8)
        self.playhead = app.label(self.monitor, "", "mono", BLUE, translate=False,
                                  fg_color=PANEL, corner_radius=6, padx=8)
        self.playhead.place(relx=1, rely=1, x=-11, y=-8, anchor="se")
        toolbar = ctk.CTkFrame(self.window, fg_color="transparent")
        toolbar.pack(fill="x", padx=19, pady=(6, 3))
        app.label(toolbar, "Timeline", "heading").pack(side="left")
        app.label(toolbar, "Video / Waveform", "small", MUTED).pack(side="left", padx=9)
        app.button(toolbar, "Fit", lambda: self.timeline.set_zoom(1), width=57, height=30,
                   hint=app.t("Fit the whole video")).pack(side="right")
        app.button(toolbar, "+", lambda: self.timeline.set_zoom(self.timeline.zoom * 2), width=34, height=30,
                   hint=app.t("Zoom in")).pack(side="right", padx=4)
        self.zoom_label = app.label(toolbar, "1×", "mono", BLUE, translate=False, width=35)
        self.zoom_label.configure(anchor="center")
        self.zoom_label.pack(side="right")
        app.button(toolbar, "−", lambda: self.timeline.set_zoom(self.timeline.zoom / 2), width=34, height=30,
                   hint=app.t("Zoom out")).pack(side="right", padx=4)
        self.timeline = Timeline(self.window, self)
        self.timeline.pack(fill="x", padx=19)

        cuts = ctk.CTkFrame(self.window, fg_color="transparent")
        cuts.pack(fill="x", padx=19, pady=(2, 3))
        app.label(cuts, "Fragments", "heading").pack(side="left")
        self.fragment_count = app.label(cuts, "", "mono", BLUE, translate=False)
        self.fragment_count.pack(side="left", padx=9)
        app.button(cuts, "Add fragment", self.add_fragment, width=145, height=30, role="cobalt").pack(side="right")
        app.button(cuts, "Split here", self.split_fragment, width=112, height=30).pack(side="right", padx=5)
        self.remove_button = app.button(cuts, "Remove", self.remove_fragment, width=85, height=30, role="plain")
        self.remove_button.pack(side="right")
        self.fragment_rail = tk.Canvas(self.window, highlightthickness=0, borderwidth=0,
                                       height=round(34 * scale), bg=tone(BG), takefocus=1)
        self.fragment_rail.pack(fill="x", padx=19)
        self.fragment_rail.bind("<Button-1>", self.pick_fragment)
        self.fragment_rail.bind("<MouseWheel>", self.scroll_fragments)
        self.fragment_rail.bind("<Left>", lambda _: self.select_fragment(max(0, self.active - 1)))
        self.fragment_rail.bind("<Right>", lambda _: self.select_fragment(min(len(self.fragments) - 1, self.active + 1)))
        self.fragment_rail.bind("<Configure>", lambda _: self.draw_fragments(True))
        times = ctk.CTkFrame(self.window, fg_color="transparent")
        times.pack(fill="x", padx=19, pady=(6, 3))
        self.fields = {}
        for name, caption in (("start", "Start"), ("end", "End")):
            app.label(times, caption, "small", MUTED).pack(side="left", padx=(0 if name == "start" else 12, 6))
            field = app.entry(times, "00:00.000")
            field.configure(width=107, height=32, font=app.fonts["mono"])
            field.pack(side="left")
            field.bind("<Return>", lambda _: self.commit_fields())
            field.bind("<FocusOut>", lambda _, handle=name: self.commit_fields(handle))
            self.fields[name] = field
        app.label(times, "Export", "small", MUTED).pack(side="left", padx=(15, 6))
        self.output_menu = app.menu(times, tuple(self.formats), app.t(self.format.label), self.select_format, width=178)
        self.output_menu.configure(height=33)
        self.output_menu.pack(side="left")
        app.button(times, "Full video", self.reset, width=122, height=33).pack(side="right")
        footer = ctk.CTkFrame(self.window, fg_color="transparent")
        footer.pack(fill="x", padx=19, pady=(4, 10))
        self.proxy_button = app.button(footer, "Include H.264 proxy", self.toggle_proxy, width=192,
                                       role="check", align="left", selected=self.include_proxy, height=32)
        self.status = app.label(footer, "", "small", MUTED, wraplength=440)
        self.status.pack(side="left", fill="x", expand=True)
        app.button(footer, "Apply selection", self.save, width=163, height=36, role="cobalt").pack(side="right")
        app.button(footer, "Cancel", self.close, width=89, height=36).pack(side="right", padx=(0, 7))
        self.fields_from_range()
        self.draw_fragments(True)
        self.refresh_proxy_control()
        self.refresh_inspector()
        self.show_frame(thumbnail)
        self.set_loading()
        self.window.deiconify()
        self.window.grab_set()
        window_theme(self.window)
        if app.settings["motion"]:
            self.window.attributes("-alpha", .88)
            app.motion.start(self.window, "appear", .16,
                             lambda phase: self.window.attributes("-alpha", .88 + .12 * ease(phase)))
        self.window.after_idle(self.timeline.canvas.focus_set)

    @property
    def start(self):
        return self.fragments[self.active].start

    @property
    def end(self):
        return self.fragments[self.active].end

    def close(self):
        if self.cancel.is_set():
            return
        self.cancel.set()
        for timer in (self.timer, self.inspector_timer):
            if timer is not None:
                self.window.after_cancel(timer)
        self.app.motion.forget(self.window)
        self.window.grab_release()
        self.window.destroy()
        self.on_close(self)

    def draw_fragments(self, reveal=False):
        rail = self.fragment_rail
        scale = self.window._get_window_scaling()
        cell_width = round(159 * scale)
        rail.delete("all")
        rail.configure(bg=tone(BG))
        for index, clip in enumerate(self.fragments):
            x = index * cell_width
            active = index == self.active
            fill = blend(tone(PANEL), tone(COBALT), .26) if active else tone(PANEL)
            rounded(rail, (x + 1, 1, x + cell_width - 5, 33 * scale), 6 * scale,
                    fill, tone(BLUE if active else BORDER))
            rail.create_text(x + 10 * scale, 17 * scale, anchor="w", fill=tone(BLUE if active else TEXT),
                             font=("Consolas", -max(1, round(11 * scale))),
                             text=f"{index + 1:02d}   {timecode(clip.start)[:-2]} – {timecode(clip.end)[:-2]}")
        width = max(rail.winfo_width(), cell_width * len(self.fragments))
        rail.configure(scrollregion=(0, 0, width, 34 * scale), xscrollincrement=1)
        if reveal:
            left = rail.canvasx(0)
            if self.active * cell_width < left or (self.active + 1) * cell_width > left + rail.winfo_width():
                rail.xview_moveto(self.active * cell_width / width)
        self.fragment_count.configure(text=f"{len(self.fragments):02d}")
        self.remove_button.configure(state="normal" if len(self.fragments) > 1 else "disabled")

    def pick_fragment(self, event):
        self.fragment_rail.focus_set()
        width = round(159 * self.window._get_window_scaling())
        index = int(self.fragment_rail.canvasx(event.x) // width)
        if 0 <= index < len(self.fragments):
            self.select_fragment(index)

    def scroll_fragments(self, event):
        self.fragment_rail.xview_scroll(-72 if event.delta > 0 else 72, "units")
        return "break"

    def select_fragment(self, index, seek=True):
        if self.active == index:
            return
        self.active = index
        if seek:
            self.cursor = self.start
            self.timeline.reveal(self.cursor)
        self.fields_from_range()
        self.draw_fragments(True)
        if seek:
            self.seek()

    def add_fragment(self):
        if not self.commit_fields(preserve_cursor=True) or len(self.fragments) >= MAX_FRAGMENTS:
            if len(self.fragments) >= MAX_FRAGMENTS:
                self.notice("This selection can contain up to 24 fragments.")
            return
        length = min(self.duration, max(.05, min(self.timeline.span * .18, 6)))
        start = round(min(self.cursor, self.duration - length), 3)
        clip = ClipRange(start, min(self.duration, round(start + length, 3)))
        if self.fragments == [ClipRange(0.0, self.duration)]:
            self.fragments[0] = clip
            self.cursor = self.start
            self.fields_from_range()
            self.draw_fragments(True)
            self.seek()
        else:
            self.fragments.append(clip)
            self.select_fragment(len(self.fragments) - 1)

    def split_fragment(self):
        if not self.commit_fields(preserve_cursor=True):
            return
        if len(self.fragments) >= MAX_FRAGMENTS:
            self.notice("This selection can contain up to 24 fragments.")
            return
        if not self.start + .05 <= self.cursor <= self.end - .05:
            self.notice("Move the playhead inside the active fragment.")
            return
        self.fragments[self.active:self.active + 1] = [ClipRange(self.start, self.cursor), ClipRange(self.cursor, self.end)]
        self.select_fragment(self.active + 1)

    def remove_fragment(self):
        if len(self.fragments) > 1:
            self.fragments.pop(self.active)
            self.active = min(self.active, len(self.fragments) - 1)
            self.cursor = self.start
            self.timeline.reveal(self.cursor)
            self.fields_from_range()
            self.draw_fragments(True)
            self.seek()

    def fields_from_range(self):
        for name, field in self.fields.items():
            field.delete(0, "end")
            field.insert(0, timecode(getattr(self, name)))
        self.update_range()

    def update_range(self):
        self.length.configure(text=f"{self.app.t('Duration')}  {timecode(self.end - self.start)}")
        self.playhead.configure(text=timecode(self.cursor))
        self.timeline.draw()
        if self.inspector_timer is None:
            self.inspector_timer = self.window.after(55, self.refresh_inspector)

    def refresh_inspector(self):
        if self.inspector_timer is not None:
            self.window.after_cancel(self.inspector_timer)
            self.inspector_timer = None
        self.inspector.refresh(self.export_format(), self.end - self.start, bool(self.selected_clips()), len(self.fragments))

    def export_format(self):
        if self.format.mode == "PRORES" and self.include_proxy:
            return replace(self.format, additional_proxy=True)
        return self.format

    def refresh_proxy_control(self):
        if self.format.mode == "PRORES":
            self.proxy_button.pack(side="left", before=self.status)
        else:
            self.proxy_button.pack_forget()

    def toggle_proxy(self):
        self.include_proxy = not self.include_proxy
        self.proxy_button.select(self.include_proxy)
        self.refresh_inspector()

    def select_format(self, label):
        self.format = self.formats.get(label) or next(option for option in self.formats.values() if option.label == label)
        self.output_menu.configure(text=self.app.t(self.format.label))
        self.formats = {self.app.t(option.label): option for option in
                        self.app.output_formats(self.format)}
        self.refresh_proxy_control()
        self.refresh_inspector()

    def zoom_changed(self):
        self.zoom_label.configure(text=f"{self.timeline.zoom:g}×")

    def move(self, handle, value):
        value = min(self.duration, round(max(0, value), 3))
        if handle == "start":
            value = max(0.0, min(self.end - .05, value))
            self.fragments[self.active] = ClipRange(value, self.end)
        elif handle == "end":
            value = min(self.duration, max(self.start + .05, value))
            self.fragments[self.active] = ClipRange(self.start, value)
        if handle != "cursor":
            self.fields_from_range()
            self.draw_fragments()
        if value == self.cursor:
            return
        self.cursor = value
        if not self.timeline.grabbed:
            self.timeline.reveal(value)
        self.update_range()
        self.notice("")
        self.seek()

    def commit_fields(self, handle=None, preserve_cursor=False):
        if self.cancel.is_set():
            return False
        clip = self.fragments[self.active]
        if all(field.get() == timecode(getattr(clip, name)) for name, field in self.fields.items()):
            return True
        try:
            candidate = ClipRange(*(parse_timecode(field.get()) for field in self.fields.values()))
        except ValueError:
            candidate = None
        if candidate is None or not candidate.valid(self.duration):
            self.notice("Choose a valid start and end inside the video.")
            return False
        self.fragments[self.active] = ClipRange(candidate.start, min(self.duration, candidate.end))
        if not preserve_cursor:
            self.cursor = self.end if handle == "end" else self.start
        self.timeline.reveal(self.cursor)
        self.fields_from_range()
        self.draw_fragments()
        self.seek()
        self.notice("")
        return True

    def reset(self):
        self.fragments = [ClipRange(0.0, self.duration)]
        self.active = 0
        self.cursor = 0.0
        self.timeline.set_zoom(1)
        self.notice("")
        self.fields_from_range()
        self.draw_fragments(True)
        self.seek()

    def selected_clips(self):
        if len(self.fragments) == 1 and self.start == 0 and self.end >= self.duration - .001:
            return ()
        return tuple(self.fragments)

    def save(self):
        if not self.commit_fields():
            return
        clips = self.selected_clips()
        if any(not clip.valid(self.duration) for clip in clips):
            self.notice("Choose a valid start and end inside the video.")
            return
        self.apply(clips, self.export_format())
        self.close()

    def notice(self, message):
        self.status.configure(text=self.app.t(message), text_color=ERROR if message else MUTED)

    def waveform_ready(self, peaks):
        self.waveform = peaks or ()
        self.wave_message = "Waveform unavailable" if peaks is None else "No audio track" if not peaks else ""
        self.timeline.draw()

    def resize_monitor(self, _event):
        if self.frame is not None and not self.cancel.is_set():
            self.show_frame(self.frame, resize=True)

    def show_frame(self, frame, resize=False):
        if not resize and frame is self.frame and self.frame_image is not None:
            return
        self.frame = frame
        if frame is not None:
            scale = self.monitor._get_widget_scaling()
            width = max(60, round(self.monitor.winfo_width() / scale) - 16)
            height = max(60, round(self.monitor.winfo_height() / scale) - 10)
            if self.monitor.winfo_width() <= 1:
                width, height = self.monitor_width - 20, 206
            fitted = ImageOps.contain(frame, (width, height), Image.Resampling.BILINEAR)
            self.frame_image = ctk.CTkImage(fitted, size=fitted.size)
            self.screen.configure(image=self.frame_image, text="")
        else:
            self.frame_image = None
            self.screen.configure(text=self.app.t("Preview frame unavailable"), image=None)

    def set_loading(self):
        self.preview_notice("Loading frame…")

    def preview_failed(self):
        # Clear the in-flight marker so the same position can be retried on click.
        self.requested = None
        self.preview_notice("Preview frame unavailable")

    def preview_notice(self, message):
        if message:
            self.preview_status.configure(text=self.app.t(message))
            self.preview_status.place(x=11, y=8)
        else:
            self.preview_status.place_forget()

    def seek(self):
        self.serial += 1
        position = round(self.cursor, 3)
        if position in self.cache:
            self.show_frame(self.cache[position])
            self.cache.move_to_end(position)
            self.preview_notice("")
            return
        if self.timeline.grabbed:
            tile = min(self.tile_count - 1, int(self.cursor * self.tile_count / self.duration))
            if tile in self.filmstrip:
                self.show_frame(self.filmstrip[tile])
                self.preview_notice("Timeline preview")
        if self.timer is None:
            self.timer = self.window.after(80 if self.timeline.grabbed else 30, self.seek_now)

    def seek_now(self):
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.timer = None
        position = round(self.cursor, 3)
        if position in self.cache:
            self.show_frame(self.cache[position])
            self.cache.move_to_end(position)
            self.preview_notice("")
        elif self.requested != (self.serial, position):
            if not self.timeline.grabbed:
                self.set_loading()
            self.requested = (self.serial, position)
            self.request(self, self.serial, position)

    def frame_ready(self, serial, position, picture, tile=None):
        if self.cancel.is_set():
            return
        if tile is not None:
            if picture is not None:
                self.filmstrip[tile] = picture
                self.timeline.draw()
            return
        if picture is not None:
            self.cache[position] = picture
            self.cache.move_to_end(position)
            if len(self.cache) > 40:
                self.cache.popitem(last=False)
        if serial == self.serial:
            self.requested = None
            if picture is not None:
                self.show_frame(picture)
            self.preview_notice("" if picture is not None else "Preview frame unavailable")
