"""Local, non-blocking character scene for the MediaVault sidebar."""

from __future__ import annotations

import math
import time
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from core import resource
from interface import ACCENT, BORDER, ELEVATED, MUTED, SIDEBAR, TEXT, blend as mix_color, tone
from mascot_motion import (
    ARMS, MOTTO_ACCENT, MOTTO_END, MOTTO_OPEN, MascotMotion, action_arms,
    celebration_pose, focus_pose, mix_arms, motto_pose, peek_pose, rest_arms,
)
from veyr_animation import ATLAS_COLUMNS, GUEST_GROUPS, TRAVEL, smooth, walk_distance, walk_weight


MASCOT = "assets/mediavault-mascot.png"
VEYR = "assets/veyr-visit-sprites.webp"
SCENE_WIDTH, SCENE_HEIGHT = 186, 202
FLOOR = 184
WELCOME = "Hey, editor! What are we saving today?"
MOTTO = "The world is yours, take it!"
CHAT = {
    "Download": "What would you like to save today?",
    "Queue": "I'll keep you company while those finish.",
    "Library": "Did you find the clip you were looking for?",
}
IDLE_CHAT = (
    "How's that edit coming along?",
    "Skip the sketchy download sites.",
    "Found a good clip? Save it for your next cut.",
)
HAND_APPROACH, HAND_TOUCH, HAND_LIFTED = 2.20, 2.98, 6.14
DOWNLOAD_LINES = {
    "Preparing": "Getting the download ready…",
    "Downloading": "Keeping an eye on your clip.",
    "Processing": "Finishing your file…",
}


def load_sprite(filename):
    with Image.open(resource(filename)) as source:
        return source.convert("RGBA")


def load_atlas(filename, columns, count):
    source = load_sprite(filename)
    tile = source.width // columns
    if not tile or source.width != columns * tile or source.height < math.ceil(count / columns) * tile:
        raise OSError("Invalid sprite atlas")
    frames = []
    for index in range(count):
        x, y = index % columns * tile, index // columns * tile
        frames.append(source.crop((x, y, x + tile, y + tile)))
    return frames


def stage_image(width, height):
    """A neutral pool of light behind the existing character artwork."""
    image = Image.new("RGB", (width, height))
    pixels = []
    dark = tone(SIDEBAR) == SIDEBAR[1]
    for y in range(height):
        for x in range(width):
            u, v = x / width, y / height
            pool = math.exp(-(((u - .54) / .61) ** 2 + ((v - .78) / .35) ** 2) * 1.8)
            shade = int(17 + 27 * pool) if dark else int(248 - 24 * pool)
            pixels.append((shade, shade, shade if dark else shade - 2))
    image.putdata(pixels)
    radius = round(width * .066)
    mask = Image.new("L", image.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=255)
    backdrop = Image.new("RGB", image.size, tone(SIDEBAR))
    backdrop.paste(image, mask=mask)
    ImageDraw.Draw(backdrop).rounded_rectangle(
        (0, 0, width - 1, height - 1), radius, outline=tone(BORDER), width=max(1, width // 186),
    )
    return backdrop


class Companion(ctk.CTkFrame):
    MODES = {"Animated": "animated", "Still": "still", "Hidden": "hidden"}
    CHAT_INTERVAL = 66
    DANCE_INTERVAL = 142
    FIRST_MOTTO = 310
    MOTTO_INTERVAL = 420
    FIRST_VISIT = 216
    VISIT_INTERVAL = 480
    VISIT_DURATION = 8.6
    VEYR_LINES = (
        "Good work. Take a breath.",
        "Take your time. Make it count.",
        "One good cut at a time.",
    )
    DANCE_DURATION = 2.45
    WAVE_DURATION = 2.0
    BUBBLE_DURATION = 7.0
    PEEK_DURATION = 2.45
    CELEBRATION_DURATION = 2.85

    def __init__(self, parent, app, *, row):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.mode = "hidden"
        self.timer = None
        self.started = self.ends = 0.0
        self.activity = ""
        self.download_stage = ""
        self.download_started = 0.0
        self.download_fraction = None
        self.pending_celebration = False
        self.line = ""
        self.line_until = 0.0
        self.chat_index = 0
        self.visit_index = 0
        self.last_line = ""
        self.pointer = None
        self.size = None
        self.scene_bg = None
        self.mascot = None
        self.guest = None
        self.mascot_motion = None
        self.mascot_photo = None
        self.mascot_cache_key = None
        self.guest_frames = {}
        self.sprites = {}
        self.frames = {}
        self.scale = 1.0
        self.last_hidden = None
        self.canvas = tk.Canvas(self, bg=tone(SIDEBAR), highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", self._resize)
        self.canvas.bind("<Motion>", self._follow)
        self.canvas.bind("<Leave>", self._unfollow)
        self.say_hi = app.button(self, "Say hi", lambda: self.play("wave"), height=31,
                                 role="plain", icon="wave", align="left")
        self.say_hi.pack(fill="x", pady=(6, 0))
        self.grid(row=row, column=0, sticky="sew", padx=12, pady=(4, 0))
        self.set_mode(app.settings["companion"])

    def _set_scaling(self, *args, **kwargs):
        super()._set_scaling(*args, **kwargs)
        if hasattr(self, "canvas"):
            self._resize_canvas()

    def _resize_canvas(self):
        self.canvas.configure(height=round(self._apply_widget_scaling(SCENE_HEIGHT)))

    def _set_appearance_mode(self, mode):
        super()._set_appearance_mode(mode)
        if hasattr(self, "canvas"):
            self.canvas.configure(bg=tone(SIDEBAR))
            if self.size:
                self._refresh_stage()

    def _resize(self, event):
        size = (event.width, event.height)
        if size == self.size or min(size) < 10:
            return
        self.size = size
        self.scale = event.width / SCENE_WIDTH
        self.frames.clear()
        self.mascot_photo = None
        self.mascot_cache_key = None
        self._refresh_stage()

    def _refresh_stage(self):
        self.scene_bg = ImageTk.PhotoImage(stage_image(*self.size), master=self.canvas)
        self._layout()
        now = time.monotonic()
        if self.mode != "hidden":
            self._render_scene(now)

    def _layout(self):
        c = self.canvas
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self.scene_bg)
        c.create_oval(*self._xy(16, 165, 170, 194), outline=tone(BORDER))
        c.create_arc(*self._xy(16, 165, 170, 194), start=19, extent=94,
                     style="arc", outline=mix_color(tone(BORDER), tone(MUTED), .31),
                     width=max(1, round(self.scale)))
        self.shadow = c.create_oval(*self._xy(55, 179, 131, 189), fill=tone(("#C6C5C3","#181818")), outline="")
        self.guest_shadow = c.create_oval(0, 0, 0, 0, fill=tone(("#C6C5C3","#181818")), outline="", state="hidden")
        self.globe = [c.create_oval(0, 0, 0, 0, state="hidden", tags="globe") for _ in range(4)]
        self.sprites = {
            "mascot": c.create_image(0, 0, anchor="s", state="hidden"),
            "guest": c.create_image(0, 0, anchor="s", state="hidden"),
        }
        c.tag_bind(self.sprites["mascot"], "<Button-1>", lambda _: self.play("wave"))
        c.create_oval(*self._xy(12, 14, 17, 19), fill=tone(MUTED), outline="")
        self.speaker = c.create_text(*self._xy(23, 16), anchor="w", fill=tone(TEXT),
                                     font=self._font(10, "bold"), text="MediaVault")
        self.bubble_tail = c.create_polygon(*self._xy(124, 73, 139, 73, 131, 80),
                                            fill=tone(ELEVATED), state="hidden")
        self.bubble = c.create_polygon(
            *self._xy(12, 29, 20, 29, 166, 29, 174, 29, 174, 37, 174, 67,
                      174, 75, 166, 75, 20, 75, 12, 75, 12, 67, 12, 37),
            smooth=True, splinesteps=12, fill=tone(ELEVATED), state="hidden",
        )
        self.bubble_text = c.create_text(
            *self._xy(20, 52), anchor="w", justify="left", fill=tone(TEXT),
            width=round(146 * self.scale), font=self._font(11, "normal"),
        )
        first, second = MOTTO.split(", ")
        self.motto_text = [
            c.create_text(0, 0, anchor="w", text=first + ",", font=self._font(12, "normal"), state="hidden"),
            c.create_text(0, 0, anchor="w", text=second, font=self._font(16, "bold"), state="hidden"),
        ]
        self.progress_track = c.create_line(*self._xy(23, 68, 163, 68), width=max(1, round(2 * self.scale)),
                                            fill=tone(BORDER), capstyle="round", state="hidden")
        self.progress_fill = c.create_line(*self._xy(23, 68, 23, 68), width=max(1, round(2 * self.scale)),
                                           fill=tone(ACCENT), capstyle="round", state="hidden")
        self.sparks = [c.create_line(0, 0, 0, 0, state="hidden", capstyle="round",
                                     width=max(1, round(1.6 * self.scale))) for _ in range(12)]

    def _font(self, size, weight):
        return "Segoe UI", -max(1, round(size * self.scale)), weight

    def _xy(self, *coords):
        return tuple(round(value * self.scale) for value in coords)

    def _follow(self, event):
        if self.mode == "animated":
            self.pointer = event.x / self.scale

    def _unfollow(self, _event):
        self.pointer = None

    def set_mode(self, mode):
        self.mode = mode
        self.stop()
        self.activity = self.line = ""
        self.pointer = None
        self.last_hidden = None
        if mode == "hidden":
            self.pending_celebration = False
            self.grid_remove()
            return
        if self.mascot is None:
            try:
                self.mascot = load_sprite(MASCOT)
                self.mascot_motion = MascotMotion(self.mascot)
            except OSError:
                self.mascot = self.app.brand_mark
            try:
                self.guest = load_atlas(VEYR, ATLAS_COLUMNS, sum(count for _, count in GUEST_GROUPS))
                offset = 0
                for name, count in GUEST_GROUPS:
                    self.guest_frames[name] = self.guest[offset:offset + count]
                    offset += count
            except OSError:
                self.guest = None
        self.grid()
        self._resize_canvas()
        now = time.monotonic()
        self.next_chat = now + 2.5
        self.next_dance = now + self.DANCE_INTERVAL
        self.next_motto = now + self.FIRST_MOTTO
        self.next_visit = now + self.FIRST_VISIT
        self.blink_origin = now
        self.rest_origin = now
        self._tick()

    def refresh_language(self):
        self.say_hi.configure(text=self.app.t("Say hi"))
        if self.size and self.mode != "hidden":
            self._render_scene(time.monotonic())

    def stop(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None

    def _speak(self, line, now):
        self.line = line
        self.last_line = line
        self.line_until = now + self.BUBBLE_DURATION

    def link_received(self):
        self.play("peek")

    def download_updated(self, stage, fraction=None):
        previous = self.download_stage
        self.download_stage = stage if stage in DOWNLOAD_LINES else ""
        self.download_fraction = fraction if self.download_stage == "Downloading" else None
        if self.download_stage and (not previous or stage == "Preparing"):
            self.download_started = time.monotonic()
            if self.activity not in ("visit", "celebrate", "peek"):
                self.activity = self.line = ""

    def download_completed(self):
        if self.mode == "hidden":
            return
        if self.activity in ("visit", "celebrate") or not self.winfo_viewable():
            # Several results in a fast queue get one follow-up reaction, not a backlog.
            self.pending_celebration = True
        else:
            self.play("celebrate")

    def play(self, activity):
        if self.mode == "hidden" or (activity == "visit" and self.guest is None):
            return
        if self.activity in ("visit", "celebrate"):
            return
        now = time.monotonic()
        self.activity = activity
        self.started = now
        duration, line = {
            "wave": (self.WAVE_DURATION, "Hi! Good to see you."),
            "dance": (self.DANCE_DURATION, "A little wave between edits."),
            "visit": (self.VISIT_DURATION, self.VEYR_LINES[self.visit_index % len(self.VEYR_LINES)]),
            "peek": (self.PEEK_DURATION, "Ooh, a new link!"),
            "celebrate": (self.CELEBRATION_DURATION, "It's saved. Happy editing!"),
            "motto": (MOTTO_END, MOTTO),
        }[activity]
        self.ends = now + duration
        self.next_chat = max(self.next_chat, now + 16)
        if activity == "visit":
            self.line = line
            self.line_until = self.ends - 2 if self.mode == "animated" else self.ends
            self.visit_index += 1
        else:
            self._speak(line, now)
            if activity in ("peek", "celebrate", "motto"):
                self.line_until = self.ends
            if activity == "motto":
                self.next_motto = now + self.MOTTO_INTERVAL
        if self.size:
            self._render_scene(now)

    def _tick(self):
        self.timer = None
        if self.mode == "hidden":
            return
        now = time.monotonic()
        if not self.winfo_viewable():
            self.last_hidden = now
            self.timer = self.after(350, self._tick)
            return
        if self.last_hidden is not None:
            self.last_hidden = None
            if self.activity:
                self.activity = self.line = ""
            self.rest_origin = now
            self.next_chat = max(self.next_chat, now + 2.0)
            self.next_dance = max(self.next_dance, now + 15)
            self.next_motto = max(self.next_motto, now + 20)
            self.next_visit = max(self.next_visit, now + 25)
        if now >= self.ends:
            self.activity = ""
        if not self.activity and self.pending_celebration:
            self.pending_celebration = False
            self.play("celebrate")
        elif not self.activity and not self.download_stage and self.guest is not None and now >= self.next_visit:
            self.next_visit = now + self.VISIT_INTERVAL
            self.play("visit")
        elif not self.activity and not self.download_stage and self.mode == "animated" and now >= self.next_motto:
            self.play("motto")
        elif not self.activity and not self.download_stage and self.mode == "animated" and now >= self.next_dance:
            self.next_dance = now + self.DANCE_INTERVAL
            self.play("dance")
        elif not self.activity and not self.download_stage and now >= self.next_chat:
            self.next_chat = now + self.CHAT_INTERVAL
            self._speak(self._next_line(), now)
        if self.size:
            self._render_scene(time.monotonic())
        rate = (24 if self.activity else 55) if self.mode == "animated" else 350
        self.timer = self.after(rate, self._tick)

    def _next_line(self):
        lines = (CHAT.get(self.app.page, IDLE_CHAT[0]), *IDLE_CHAT)
        while True:
            line = WELCOME if self.chat_index == 0 else lines[(self.chat_index - 1) % len(lines)]
            self.chat_index += 1
            if line != self.last_line:
                return line

    def _guest_photo(self, state, phase):
        if state not in self.frames:
            size = max(1, round(108 * self.scale))
            self.frames[state] = [
                ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS), master=self.canvas)
                for image in self.guest_frames[state]
            ]
        frames = self.frames[state]
        return frames[round(phase * (len(frames) - 1))]

    def _visit_pose(self, elapsed, animated):
        arrived, hand_down, hand_up, turn, departed = HAND_APPROACH, HAND_TOUCH, 5.42, HAND_LIFTED, 6.56
        mark = 81

        if not animated:
            return self._guest_photo("pet", .5), mark, 1, .7, .5, 0
        if elapsed < arrived:
            progress = elapsed / arrived
            distance = walk_distance(progress)
            step = walk_weight(progress)
            return self._guest_photo("walk_right", progress), mark - TRAVEL + distance, smooth(progress), 0, 0, step
        if elapsed < hand_down:
            phase = (elapsed - arrived) / (hand_down - arrived)
            return self._guest_photo("reach", phase), mark, 1, 0, 0, 0
        if elapsed < hand_up:
            phase = (elapsed - hand_down) / (hand_up - hand_down)
            response = smooth((phase - .045) / .32)
            glide = smooth(phase)
            return self._guest_photo("pet", phase), mark, 1, response, glide, 0
        if elapsed < turn:
            phase = (elapsed - hand_up) / (turn - hand_up)
            response = 1 - smooth(phase / .56)
            return self._guest_photo("release", phase), mark, 1, response, 1, 0
        if elapsed < departed:
            return self._guest_photo("turn", (elapsed - turn) / (departed - turn)), mark, 1, 0, 0, 0
        progress = min(1.0, (elapsed - departed) / (self.VISIT_DURATION - departed))
        distance = walk_distance(progress)
        step = walk_weight(progress, departing=True)
        return self._guest_photo("walk_left", progress), mark - distance, 1 - smooth(progress), 0, 0, step

    def _render_mascot(self, x, arms, look, eyelids, shift, drop, tilt, pressure, step, air, expression, mouth):
        size = max(1, round(119 * self.scale))
        shape = (size, arms, look, eyelids, shift, drop, tilt, pressure, step, air, expression, mouth)
        if self.mascot_cache_key != shape:
            frame = (self.mascot_motion.render(*shape) if self.mascot_motion
                     else self.mascot.resize((size, size), Image.Resampling.LANCZOS))
            # Keep one Tk image alive. Updating it avoids allocating a new canvas bitmap on each tick.
            if self.mascot_photo is None:
                self.mascot_photo = ImageTk.PhotoImage(frame, master=self.canvas)
            else:
                self.mascot_photo.paste(frame)
            self.mascot_cache_key = shape
        self._place("mascot", self.mascot_photo, x, FLOOR + 6.2 - air * .74)

    def _render_sparks(self, phase, x):
        if not 0 <= phase <= 1:
            for item in self.sparks:
                self.canvas.itemconfigure(item, state="hidden")
            return
        colours = ("#B39AFF", "#6F9CFB", "#ECE4FF", "#D99CF9")
        for index, item in enumerate(self.sparks):
            angle = math.tau * index / len(self.sparks) + .28
            life = phase - (index % 3) * .065
            if not 0 <= life < .84:
                self.canvas.itemconfigure(item, state="hidden")
                continue
            reach = 20 + 48 * smooth(life)
            xx = x + math.cos(angle) * reach
            yy = 124 + math.sin(angle) * reach * .70 + 27 * life ** 2
            length = (3 + index % 4) * (1 - smooth(life))
            self.canvas.coords(item, *self._xy(xx, yy, xx + math.cos(angle) * length,
                                                yy + math.sin(angle) * length))
            self.canvas.itemconfigure(item, fill=colours[index % 4], state="normal")

    def _render_progress(self, now, visible, animated):
        if not visible:
            for item in (self.progress_track, self.progress_fill):
                self.canvas.itemconfigure(item, state="hidden")
            return
        fraction = self.download_fraction
        if fraction is None:
            position = (now - self.download_started) % 1.65 / 1.65 if animated else .45
            start = 23 + position * 109
            end = start + 31
        else:
            start, end = 23, 23 + 140 * min(1.0, max(0.0, fraction))
        self.canvas.coords(self.progress_fill, *self._xy(start, 68, end, 68))
        for item in (self.progress_track, self.progress_fill):
            self.canvas.itemconfigure(item, state="normal")

    def _render_motto(self, elapsed, active):
        c = self.canvas
        for item, cue, y in zip(self.motto_text, (MOTTO_OPEN, MOTTO_ACCENT), (41, 62)):
            reveal = smooth((elapsed - cue) / .16) if active else 0
            if reveal:
                c.coords(item, *self._xy(20, y + 3 * (1 - reveal)))
                c.itemconfigure(item, state="normal", fill=mix_color(tone(ELEVATED), tone(TEXT), reveal))
            else:
                c.itemconfigure(item, state="hidden")

        appear = smooth((elapsed - MOTTO_OPEN) / .42) * (1 - smooth((elapsed - 5.32) / .66)) if active else 0
        if not appear:
            c.itemconfigure("globe", state="hidden")
            return
        lift = smooth((elapsed - 2.19) / .62)
        pulse = math.exp(-((elapsed - (MOTTO_ACCENT + .12)) / .21) ** 2)
        x = 161 - lift * 4
        y = 110 - lift * 15 + math.sin(elapsed * 3.2) * 1.4
        radius = (10.4 + 1.3 * pulse) * appear
        meridian = radius * (.39 + .25 * math.cos(elapsed * 2.5))
        dark = tone(SIDEBAR) == SIDEBAR[1]
        background = "#1c1c1c" if dark else "#eeeeec"
        wire = tone(("#564099", "#D3C4FF"))
        dot_angle = elapsed * 1.9
        dot_x, dot_y = x + radius * math.cos(dot_angle), y + radius * math.sin(dot_angle)
        trail = 1.6 * appear
        bounds = (
            (x - radius, y - radius, x + radius, y + radius),
            (x - meridian, y - radius, x + meridian, y + radius),
            (x - radius, y - radius * .40, x + radius, y + radius * .40),
            (dot_x - trail, dot_y - trail, dot_x + trail, dot_y + trail),
        )
        for item, box, brightness in zip(self.globe, bounds, (1, .66, .53, 1)):
            c.coords(item, *self._xy(*box))
            color = mix_color(background, wire, appear * brightness)
            c.itemconfigure(item, state="normal", outline=color, width=max(1, round(self.scale)))
        c.itemconfigure(self.globe[-1], fill=mix_color(background, tone(TEXT), appear))

    def _place(self, sprite, image, x, floor):
        item = self.sprites[sprite]
        self.canvas.itemconfigure(item, image=image, state="normal")
        self.canvas.coords(item, *self._xy(x, floor))

    def _render_scene(self, now):
        c = self.canvas
        visiting = self.activity == "visit"
        motto = self.activity == "motto"
        elapsed = max(0.0, now - self.started)
        animated = self.mode == "animated"
        motto_time = elapsed if animated else MOTTO_ACCENT + .75
        focusing = bool(self.download_stage) and not self.activity
        speech_cue = 3.06 if visiting else MOTTO_OPEN if motto else 0
        talking = focusing or (now < self.line_until and bool(self.line) and
                               (not animated or elapsed >= speech_cue))
        phase = min(1.0, elapsed / max(self.ends - self.started, .001))
        x = 93
        arms = ARMS["relaxed"]
        look = lids = shift = drop = tilt = pressure = step = air = mouth = 0.0
        expression = "neutral"
        if animated:
            clock = max(0, now - self.rest_origin)
            arms = action_arms(self.activity, rest_arms(clock), phase)
            shift = 1.15 * math.sin(clock * 2.1)
            drop = .9 * math.sin(clock * 2.65)
            tilt = .018 * math.sin(clock * 1.6)
            blink = (now - self.blink_origin) % 4.7
            lids = max(0.0, 1 - abs(blink - 4.55) / .105)
            if self.pointer is not None:
                look = max(-1, min(1, (self.pointer - x) / 37))
            if self.activity == "dance":
                roll = phase * math.tau * 1.85
                envelope = math.sin(math.pi * phase)
                tilt += .132 * envelope * math.sin(roll - .9)
                drop += 4 * envelope * math.sin(roll - 1.55)
                shift += 5 * envelope * math.sin(roll - .5)
                step = envelope * math.sin(roll)
        reaction = None
        if self.activity == "peek":
            reaction = peek_pose(arms, phase if animated else .39)
        elif motto:
            reaction = motto_pose(arms, motto_time)
        elif self.activity == "celebrate":
            # Release the attentive pose before the jump, then settle back into a resting stance.
            if animated:
                settle = (1 - smooth(phase / .20)) * .8
                arms = mix_arms(arms, ARMS["focus"], settle)
            reaction = celebration_pose(arms, phase if animated else .32)
        elif focusing:
            reaction = focus_pose(arms, max(0, now - self.download_started) if animated else .54)
        if reaction:
            arms, look = reaction.arms, reaction.look
            shift += reaction.shift
            drop += reaction.drop
            tilt += reaction.tilt
            pressure, step = reaction.squash, reaction.step
            air = reaction.air if animated else 0
            expression = reaction.expression
            mouth = reaction.mouth if animated else 0
        if visiting:
            friend, mark, blend, pressure, glide, footfall = self._visit_pose(elapsed, animated)
            x += 38 * blend
            arms = mix_arms(arms, ARMS["relaxed"], min(1, blend * 1.8))
            look = -blend
            step = math.sin(blend * math.tau * 2.5) * math.sin(blend * math.pi) * .74 if animated else 0
            lids = max(lids * (1 - blend), pressure * .98)
            shift = 3.8 * glide * pressure - 2.3 * pressure
            drop = 2.9 * pressure
            tilt = .10 * pressure - .057 * glide
            shadow_x = mark + 7 - 14 * smooth((elapsed - HAND_LIFTED) / .42)
            c.coords(self.guest_shadow, *self._xy(shadow_x - 17 - footfall * 3, 181,
                                                 shadow_x + 17 + footfall * 3, 187 + footfall))
            c.itemconfigure(self.guest_shadow, state="normal",
                            fill=mix_color(tone(("#C6C5C3", "#181818")), tone(("#B7B6B4", "#131313")), footfall))
        else:
            c.itemconfigure(self.sprites["guest"], state="hidden")
            c.itemconfigure(self.guest_shadow, state="hidden")
        self._render_mascot(x, arms, look, lids, shift, drop, tilt, pressure, step, air, expression, mouth)
        if visiting:
            self._place("guest", friend, mark, FLOOR)
            # The hand comes around the mascot's profile, rests on top, then clears it.
            if HAND_APPROACH <= elapsed < HAND_LIFTED or not animated:
                c.tag_raise(self.sprites["guest"], self.sprites["mascot"])
            else:
                c.tag_lower(self.sprites["guest"], self.sprites["mascot"])
        shadow_width = 29 - .42 * air
        c.coords(self.shadow, *self._xy(x - shadow_width, 180, x + shadow_width, 189))
        spark_phase = (phase - .23) / .64 if animated and self.activity == "celebrate" else -1
        self._render_sparks(spark_phase, x)
        c.itemconfigure(self.speaker, text="Veyr" if talking and visiting else "MediaVault",
                        fill=tone(TEXT))
        point = 70 if visiting else x
        c.coords(self.bubble_tail, *self._xy(point - 7, 73, point + 8, 73, point, 80))
        for item in (self.bubble, self.bubble_tail):
            c.itemconfigure(item, state="normal" if talking else "hidden")
        c.itemconfigure(self.bubble_text, state="normal" if talking and not motto else "hidden")
        if talking and not motto:
            message = DOWNLOAD_LINES[self.download_stage] if focusing else self.line
            c.coords(self.bubble_text, *self._xy(20, 46 if focusing else 52))
            c.itemconfigure(self.bubble_text, text=self.app.t(message))
        self._render_progress(now, focusing, animated)
        self._render_motto(motto_time, motto and talking)
