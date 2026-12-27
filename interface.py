"""MediaVault's neutral palette and desktop interaction primitives."""

from __future__ import annotations

import ctypes
import math
import os
import time
import tkinter as tk

import customtkinter as ctk


BG = ("#F2F1EE", "#101010")
SIDEBAR = ("#EAE9E6", "#151515")
SURFACE = ("#FAF9F6", "#191919")
ELEVATED = ("#ECEBE7", "#232323")
HOVER = ("#E1E0DB", "#2B2B2B")
PRESS = ("#D2D1CD", "#393939")
BORDER = ("#D9D7D2", "#343434")
TEXT = ("#171717", "#F5F4F1")
MUTED = ("#5D5C58", "#ADACA8")
DISABLED = ("#73726E", "#83827E")
ACCENT = ("#202020", "#F0EFEC")
ON_ACCENT = ("#FAF9F6", "#141414")
ACCENT_HOVER = ("#373737", "#FFFFFF")
ACCENT_PRESS = ("#4B4B4B", "#D1D0CD")
ERROR = ("#8A3535", "#E5A7A2")
SUCCESS = TEXT
COBALT = ("#2847D4", "#3357EE")
COBALT_HOVER = ("#3858E8", "#4B68FA")
COBALT_PRESS = ("#203AB7", "#2948D0")


def tone(colors):
    return colors[0 if ctk.get_appearance_mode() == "Light" else 1]


def blend(start, end, amount):
    return "#" + "".join(
        f"{round(int(start[i:i + 2], 16) * (1 - amount) + int(end[i:i + 2], 16) * amount):02x}"
        for i in (1, 3, 5)
    )


def ease(amount):
    return 1 - (1 - amount) ** 3


def window_theme(window):
    if os.name == "nt":
        try:
            handle = ctypes.windll.user32.GetParent(window.winfo_id())
            dark = ctypes.c_int(ctk.get_appearance_mode() == "Dark")
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        except (AttributeError, OSError):
            pass


class Motion:
    """Run short, interruptible transitions on one Tk timer."""

    def __init__(self, root, enabled):
        self.root = root
        self.enabled = enabled
        self.jobs = {}
        self.timer = None

    def start(self, owner, channel, duration, paint, done=None):
        key = owner, channel
        self.jobs.pop(key, None)
        if not self.enabled():
            paint(1)
            if done:
                done()
            return
        self.jobs[key] = (time.perf_counter(), duration, paint, done)
        if self.timer is None:
            self.timer = self.root.after(12, self.tick)

    def forget(self, owner):
        for key in tuple(self.jobs):
            if key[0] == owner:
                self.jobs.pop(key)

    def cancel(self, owner, channel):
        self.jobs.pop((owner, channel), None)

    def tick(self):
        self.timer = None
        now = time.perf_counter()
        for key, job in tuple(self.jobs.items()):
            if self.jobs.get(key) is not job:
                continue
            owner, _ = key
            if not owner.winfo_exists():
                self.jobs.pop(key)
                continue
            start, duration, paint, done = job
            amount = min(1.0, (now - start) / duration) if self.enabled() else 1.0
            if amount >= 1:
                self.jobs.pop(key)
            paint(amount)
            if amount >= 1 and done and owner.winfo_exists():
                done()
        if self.jobs and self.timer is None:
            self.timer = self.root.after(12, self.tick)

    def stop(self):
        self.jobs.clear()
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None


def rounded(canvas, box, radius, fill, outline="", width=1):
    x, y, right, bottom = box
    r = min(radius, (right - x) / 2, (bottom - y) / 2)
    if r < 1:
        return canvas.create_rectangle(x, y, right, bottom, fill=fill, outline=outline, width=width)
    points = []
    for cx, cy, start in ((right-r,y+r,-90),(right-r,bottom-r,0),(x+r,bottom-r,90),(x+r,y+r,180)):
        for i in range(7):
            angle = math.radians(start + i * 15)
            points.extend((cx+r*math.cos(angle),cy+r*math.sin(angle)))
    return canvas.create_polygon(*points, fill=fill, outline=outline, width=width)


def symbol(canvas, name, x, y, scale, color):
    """Small glyphs designed on an 18-unit grid."""
    def line(*points):
        coords = [x + p * scale if i % 2 == 0 else y + p * scale for i, p in enumerate(points)]
        canvas.create_line(*coords, fill=color, width=max(1, 1.4 * scale),
                           capstyle="round", joinstyle="round")

    def oval(left, top, right, bottom):
        canvas.create_oval(x + left*scale, y + top*scale, x + right*scale, y + bottom*scale,
                           outline=color, width=max(1, 1.35*scale))

    if name == "download":
        line(0,-7,0,2); line(-4,-2,0,2,4,-2); line(-7,3,-7,7,7,7,7,3)
    elif name == "queue":
        line(-6,-5,7,-5); line(-6,0,7,0); line(-6,5,4,5)
    elif name == "library":
        line(-7,7,-7,-7,-4,-7,-4,7,-7,7); line(-1,7,-1,-7,2,-7,2,7,-1,7)
        line(5,-6,8,6)
    elif name == "settings":
        for a,b in ((-5,-2),(0,3),(5,-1)):
            line(-7,a,b-2,a); line(b+2,a,7,a); line(b,a-2,b,a+2)
    elif name == "about":
        oval(-7,-7,7,7); line(0,0,0,4); line(0,-4,0,-3.7)
    elif name == "heart":
        points = ((0, 7), (-6, 2), (-8, -2), (-7, -5), (-4, -7), (-1, -6), (0, -4),
                  (1, -6), (4, -7), (7, -5), (8, -2), (6, 2), (0, 7))
        coords = [value for a, b in points for value in (x + a * scale, y + b * scale)]
        canvas.create_polygon(*coords, fill=color, smooth=True, splinesteps=12)
    elif name == "external":
        line(-4,4,5,-5); line(-1,-5,5,-5,5,1)
    elif name == "moon":
        line(3,-7,-2,-7,-6,-4,-7,1,-5,5,-1,7,4,6,7,3,3,3,0,0,0,-4,3,-7)
    elif name == "sun":
        oval(-3,-3,3,3)
        for a,b in ((0,1),(0,-1),(1,0),(-1,0),(.72,.72),(.72,-.72),(-.72,.72),(-.72,-.72)):
            line(a*5.7,b*5.7,a*8,b*8)
    elif name == "paste":
        line(-3,-6,-6,-6,-6,7,6,7,6,-6,3,-6); line(-3,-8,3,-8,3,-4,-3,-4,-3,-8)
    elif name == "folder":
        line(-8,6,-8,-6,-2,-6,1,-3,8,-3,8,6,-8,6)
    elif name == "check":
        line(-5,0,-1,4,6,-4)
    elif name == "chevron":
        line(-3,-1,0,2,3,-1)
    elif name == "chevron_up":
        line(-3,1,0,-2,3,1)
    elif name == "arrow":
        line(-6,0,5,0); line(1,-4,5,0,1,4)
    elif name == "play":
        line(-4,-6,6,0,-4,6,-4,-6)
    elif name == "trim":
        line(-6,-6,-6,6,-3,6); line(6,-6,6,6,3,6); line(-3,-6,-6,-6); line(3,-6,6,-6)
        line(-2,0,2,0)
    elif name == "drag":
        for a in (-2.5, 2.5):
            for b in (-5, 0, 5):
                oval(a-1, b-1, a+1, b+1)
    elif name == "wave":
        line(-7,1,-4,1,-2,-5,1,6,3,-2,5,1,8,1)
    elif name == "refresh":
        line(6,-3,4,-6,0,-7,-4,-6,-7,-2,-7,2,-4,6,0,7,4,6,6,3)
        line(3,-2,7,-2,7,-6)
    elif name == "close":
        line(-4,-4,4,4); line(4,-4,-4,4)


class Action(ctk.CTkFrame):
    """A button with shared hover, press, focus and selection motion."""

    def __init__(self, master, motion, *, text="", command=None, width=108, height=39,
                 role="quiet", icon="", tail="", align="center", font=("Segoe UI", 13, "bold"),
                 selected=False, hint="", drag=None, icon_color=None):
        super().__init__(master, width=width, height=height, fg_color="transparent", corner_radius=0)
        self.motion = motion
        self.text, self.command, self.role, self.icon, self.tail = text, command, role, icon, tail
        self.icon_color = icon_color
        self.align, self.font, self.selected, self.hint = align, font, selected, hint
        self.state = "normal"
        self.hover = self.press = self.focused = 0.0
        self.selection = float(selected)
        self.pressed = self.inside = False
        self.drag, self.drag_origin = drag, None
        self.hint_timer = self.hint_window = None
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, takefocus=1, cursor="hand2")
        self.canvas.place(relwidth=1, relheight=1)
        for event, handler in {
            "<Configure>": self.redraw, "<Enter>": self.enter, "<Leave>": self.leave,
            "<ButtonPress-1>": self.down, "<ButtonRelease-1>": self.up,
            "<B1-Motion>": self.drag_motion,
            "<FocusIn>": lambda _: self.animate("focused", 1, .10),
            "<FocusOut>": self.blur,
            "<KeyPress-space>": self.key_down, "<KeyRelease-space>": self.key_up,
            "<KeyPress-Return>": self.key_down, "<KeyRelease-Return>": self.key_up,
        }.items():
            self.canvas.bind(event, handler)

    def cget(self, key):
        if key in {"text", "command", "state"} and hasattr(self, key):
            return getattr(self, key)
        return super().cget(key)

    def configure(self, **kwargs):
        for key in ("text", "command", "state", "icon", "tail", "hint"):
            if key in kwargs:
                setattr(self, key, kwargs.pop(key))
        if kwargs:
            super().configure(**kwargs)
        if hasattr(self, "canvas"):
            self.canvas.configure(cursor="hand2" if self.state == "normal" else "arrow",
                                  takefocus=int(self.state == "normal"))
            self.redraw()

    def _set_appearance_mode(self, mode):
        super()._set_appearance_mode(mode)
        if hasattr(self, "canvas"):
            self.redraw()

    def animate(self, key, target, duration):
        start = getattr(self, key)
        if start == target:
            self.motion.cancel(self, key)
            return
        def paint(amount):
            setattr(self, key, start + (target - start) * ease(amount))
            self.redraw()
        self.motion.start(self, key, duration, paint)

    def select(self, value):
        self.selected = bool(value)
        self.animate("selection", float(self.selected), .19)

    def enter(self, _event):
        self.inside = True
        self.animate("hover", 1, .14)
        if self.hint and self.state == "normal" and self.hint_timer is None:
            self.hint_timer = self.after(500, self.show_hint)

    def leave(self, _event):
        self.inside = False
        self.hide_hint()
        self.animate("hover", 0, .17)
        if self.pressed:
            self.animate("press", 0, .10)

    def down(self, _event=None):
        if self.state == "normal" and not self.pressed:
            self.hide_hint()
            self.pressed = True
            self.drag_origin = (_event.x_root, _event.y_root) if _event is not None and self.drag else None
            self.animate("press", 1, .075)

    def up(self, event):
        inside = 0 <= event.x < self.canvas.winfo_width() and 0 <= event.y < self.canvas.winfo_height()
        self.release(inside)

    def key_down(self, _event):
        self.down()
        return "break"

    def key_up(self, _event):
        self.release(True)
        return "break"

    def blur(self, _event):
        self.pressed = False
        self.drag_origin = None
        self.animate("press", 0, .12)
        self.animate("focused", 0, .14)

    def release(self, active):
        pressed, self.pressed = self.pressed, False
        self.drag_origin = None
        if active and pressed and self.state == "normal" and self.motion.enabled():
            self.press = max(self.press, .67)
            self.redraw()
        self.animate("press", 0, .19)
        if active and pressed:
            self.invoke()

    def drag_motion(self, event):
        if self.pressed and self.drag_origin:
            x, y = self.drag_origin
            if max(abs(x - event.x_root), abs(y - event.y_root)) >= 7 * self._get_widget_scaling():
                self.release(False)
                self.update_idletasks()
                self.drag()

    def invoke(self):
        if self.state == "normal" and self.command:
            return self.command()

    def focus_set(self):
        if hasattr(self, "canvas"):
            self.canvas.focus_set()

    def show_hint(self):
        self.hint_timer = None
        if not self.inside or not self.winfo_viewable():
            return
        tip = tk.Toplevel(self.winfo_toplevel(), background=tone(SURFACE))
        tip.withdraw()
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        ctk.CTkLabel(tip, text=self.hint, text_color=TEXT, fg_color=SURFACE,
                     font=("Segoe UI", 12), padx=8, pady=3).pack()
        tip.update_idletasks()
        x = self.winfo_rootx() + self.winfo_width() - tip.winfo_reqwidth()
        y = self.winfo_rooty() - tip.winfo_reqheight() - 6
        tip.geometry(f"{x:+d}{y:+d}")
        tip.deiconify()
        self.hint_window = tip

    def hide_hint(self):
        if self.hint_timer is not None:
            self.after_cancel(self.hint_timer)
            self.hint_timer = None
        if self.hint_window is not None:
            self.hint_window.destroy()
            self.hint_window = None

    def redraw(self, _event=None):
        c = self.canvas
        width, height = c.winfo_width(), c.winfo_height()
        if min(width, height) < 3:
            return
        scale = self._get_widget_scaling()
        parent = self._apply_appearance_mode(self.cget("bg_color"))
        c.configure(bg=parent)
        c.delete("all")
        disabled = self.state != "normal"
        hover = self.hover if not disabled else 0
        press = self.press if not disabled else 0
        selected = self.selection
        y = height / 2 + scale * press
        ink = tone(DISABLED if disabled else TEXT)
        fill = tone(ELEVATED)
        border = tone(BORDER)
        outlined = self.role not in ("nav", "check", "toggle", "plain")
        if self.role in ("nav", "plain", "check", "toggle"):
            fill = blend(parent, tone(ELEVATED), selected if self.role == "nav" else 0)
        elif self.role == "primary":
            fill = tone(ELEVATED if disabled else ACCENT)
            ink = tone(DISABLED if disabled else ON_ACCENT)
            border = fill
        elif self.role == "cobalt":
            fill = tone(ELEVATED if disabled else COBALT)
            ink = tone(DISABLED) if disabled else "#FFFFFF"
            border = fill
        elif self.role == "segment":
            fill = blend(parent, tone(ACCENT), selected)
            ink = blend(tone(TEXT), tone(ON_ACCENT), selected)
            border = blend(parent, tone(ACCENT), selected)
        vibrant = self.role == "primary" or (self.role == "segment" and selected > .5)
        if self.role == "nav":
            ink = blend(tone(MUTED), tone(TEXT), max(selected, hover))
        hover_color = COBALT_HOVER if self.role == "cobalt" else ACCENT_HOVER if vibrant else HOVER
        press_color = COBALT_PRESS if self.role == "cobalt" else ACCENT_PRESS if vibrant else PRESS
        fill = blend(fill, tone(hover_color), hover * .86)
        fill = blend(fill, tone(press_color), .9 * press)
        border = blend(border if outlined else fill, tone(TEXT), .74 * self.focused)
        inset = (1 + 1.1 * press) * scale
        rounded(c, (inset, inset, width-inset-1, height-inset-1), 9*scale, fill, border,
                width=max(1, scale))
        if self.role == "nav" and selected > .02:
            c.create_line(3*scale, y-7*scale, 3*scale, y+7*scale,
                          fill=blend(fill, tone(TEXT), selected), width=2*scale, capstyle="round")
        center = width/2
        pos = 14 * scale
        if self.role == "toggle":
            box_height, box_width = 16*scale, 32*scale
            left = center-box_width/2
            rail = blend(tone(BORDER), tone(ACCENT), selected)
            rounded(c, (left,y-box_height/2,left+box_width,y+box_height/2), 8*scale, rail)
            knob = left+(8+16*selected)*scale
            radius = (5-press*.55)*scale
            c.create_oval(knob-radius,y-radius,knob+radius,y+radius,
                          fill=blend(tone(TEXT),tone(ON_ACCENT),selected),outline="")
            return
        if self.role == "check":
            x = pos + 7*scale
            box = (x-8*scale, y-8*scale, x+8*scale, y+8*scale)
            rounded(c, box, 4*scale, blend(fill,tone(ACCENT),selected),
                    blend(tone(MUTED),tone(ACCENT),selected))
            if selected > .08:
                symbol(c,"check",x,y,scale*.78,blend(fill,tone(ON_ACCENT),selected))
            pos += 25*scale
        elif self.icon:
            x = center if not self.text else pos + 6*scale
            color = tone(self.icon_color) if self.icon_color and not disabled else ink
            symbol(c,self.icon,x,y,scale*(1-press*.08),color)
            pos += 21*scale
        if self.text:
            aligned = self.align == "left" or bool(self.icon)
            c.create_text(pos if aligned else center, y, anchor="w" if aligned else "center",
                          text=self.text, font=self._apply_font_scaling(self.font), fill=ink)
        if self.tail:
            symbol(c,self.tail,width-15*scale,y,scale*.9,ink)

    def destroy(self):
        if hasattr(self, "motion"):
            self.motion.forget(self)
            self.hide_hint()
        super().destroy()


class Field(ctk.CTkEntry):
    def __init__(self, master, motion, **kwargs):
        super().__init__(master, **kwargs)
        self.motion = motion
        self.amount = 0
        self.active_border = False
        self.bind("<FocusIn>", lambda _: self.effect(True))
        self.bind("<FocusOut>", lambda _: self.effect(False))
        self.bind("<Enter>", lambda _: self.effect(self.active_border, .35))
        self.bind("<Leave>", lambda _: self.effect(self.active_border))
        self._entry.configure(insertbackground=tone(TEXT), selectbackground=tone(ACCENT),
                              selectforeground=tone(ON_ACCENT))

    def effect(self, focused, idle=0):
        self.active_border = focused
        start, end = self.amount, 1 if focused else idle
        def paint(value):
            self.amount = start + (end - start) * ease(value)
            self.configure(border_color=blend(tone(BORDER), tone(MUTED), self.amount))
        self.motion.start(self, "border", .15, paint)

    def _set_appearance_mode(self, mode):
        super()._set_appearance_mode(mode)
        if hasattr(self, "amount"):
            self.configure(border_color=blend(tone(BORDER), tone(MUTED), self.amount))
            self._entry.configure(insertbackground=tone(TEXT), selectbackground=tone(ACCENT),
                                  selectforeground=tone(ON_ACCENT))

    def destroy(self):
        if hasattr(self, "motion"):
            self.motion.forget(self)
        super().destroy()


class FloatingMenu:
    """Local option list with a single popup, focus restoration and arrow navigation."""

    def __init__(self, root, motion):
        self.root, self.motion = root, motion
        self.window = None
        self.trigger = None
        self.previous_grab = None
        root.bind("<ButtonPress-1>", self.outside, add="+")
        root.bind("<Configure>", self.reposition, add="+")

    def outside(self, event):
        if self.window and event.widget.winfo_toplevel() != self.window:
            owner = event.widget
            while owner is not None and owner != self.trigger:
                owner = getattr(owner, "master", None)
            if owner is None:
                self.close()

    def reposition(self, event):
        if event.widget is self.root:
            self.close()

    def close(self, restore=False):
        popup, trigger, previous_grab = self.window, self.trigger, self.previous_grab
        self.window = self.trigger = None
        self.previous_grab = None
        if popup:
            self.motion.forget(popup)
            popup.destroy()
        if previous_grab and previous_grab.winfo_viewable():
            previous_grab.grab_set()
        if restore and trigger and trigger.winfo_exists():
            trigger.focus_set()

    def show(self, trigger, values, callback):
        if self.trigger is trigger:
            self.close(True)
            return
        self.close()
        trigger.hide_hint()
        owner = trigger.winfo_toplevel()
        popup = tk.Toplevel(owner, background=tone(SURFACE))
        popup.withdraw()
        popup.overrideredirect(True)
        self.window, self.trigger = popup, trigger
        self.previous_grab = owner.grab_current()
        column = ctk.CTkFrame(popup, corner_radius=0, border_width=1, border_color=BORDER, fg_color=SURFACE)
        column.pack(fill="both", expand=True)
        actions = []

        def choose(value):
            trigger.configure(text=value)
            self.close(True)
            callback(value)

        def move(delta):
            focused = popup.focus_get()
            index = next((i for i, item in enumerate(actions) if item.canvas is focused), 0)
            actions[(index + delta) % len(actions)].focus_set()
            return "break"

        for value in values:
            active = value == trigger.cget("text")
            item = Action(column, self.motion, text=value, command=lambda selection=value: choose(selection),
                          role="nav", align="left", selected=active, height=34, tail="check" if active else "")
            item.pack(fill="x", padx=5, pady=(4, 0))
            actions.append(item)
        ctk.CTkFrame(column, height=5, fg_color="transparent").pack(fill="x")
        popup.bind("<Escape>", lambda _: self.close(True))
        popup.bind("<Up>", lambda _: move(-1))
        popup.bind("<Down>", lambda _: move(1))
        popup.bind("<FocusOut>", lambda _: self.root.after(70, lambda: self.check_focus(popup)))
        self.root.update_idletasks()
        left_px, top_px = trigger.winfo_rootx(), trigger.winfo_rooty()
        width = trigger.winfo_width()
        height_px = column.winfo_reqheight()
        below = top_px + trigger.winfo_height()
        direction = 1 if below + height_px + 12 < owner.winfo_rooty() + owner.winfo_height() else -1
        target = below + 5 if direction == 1 else top_px - height_px - 5

        def paint(amount):
            offset = round(6 * (1 - ease(amount)))
            popup.wm_geometry(f"{width}x{height_px}{left_px:+d}{target - direction * offset:+d}")
            try:
                popup.attributes("-alpha", .70 + .30 * ease(amount))
            except tk.TclError:
                pass

        paint(0 if self.motion.enabled() else 1)
        popup.deiconify()
        if self.previous_grab:
            popup.grab_set()
        if os.name == "nt":
            popup.attributes("-topmost", True)
        popup.lift()
        focus_item = next((item for item in actions if item.selected), actions[0])

        def focus_menu():
            if self.window is popup:
                focus_item.canvas.focus_force()

        popup.after(25, focus_menu)
        self.motion.start(popup, "appear", .15, paint)

    def check_focus(self, popup):
        if self.window is popup:
            focus = self.root.focus_get()
            if focus is not None and focus.winfo_toplevel() not in (popup, popup.master):
                self.close()


class Progress(ctk.CTkProgressBar):
    def __init__(self, master, motion, **kwargs):
        super().__init__(master, **kwargs)
        self.motion = motion
        self.target = None

    def glide(self, value):
        if value == self.target:
            return
        self.target = value
        start = self.get()
        self.motion.start(self, "value", .23, lambda amount: self.set(start + (value-start)*ease(amount)))

    def destroy(self):
        self.stop()
        if hasattr(self, "motion"):
            self.motion.forget(self)
        super().destroy()
