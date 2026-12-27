"""Export profile dialog, shared by Downloads and Settings."""

from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from core import EXPORT_LABELS, ExportProfile, private_folder
from interface import ERROR, MUTED, SURFACE, ease, window_theme


class ProfileDialog:
    def __init__(self, app, original, initial):
        self.app, self.original = app, original
        self.mode, self.quality, self.folder = initial.mode, initial.quality, initial.folder
        self.window = ctk.CTkToplevel(app, fg_color=SURFACE)
        self.window.withdraw()
        self.window.title(app.t("Export profiles"))
        self.window.transient(app)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _: self.close())
        self.window.geometry("488x362")
        self.window.resizable(False, False)
        self.removing = False

        app.label(self.window, "Edit profile" if original else "New export profile", "title").pack(
            anchor="w", padx=20, pady=(16, 8))
        app.label(self.window, "Profile name", "small", MUTED).pack(anchor="w", padx=21)
        self.name = app.entry(self.window, "e.g. B-roll")
        self.name.pack(fill="x", padx=20, pady=(3, 10))
        if original:
            self.name.insert(0, original.name)
        self.name.bind("<Return>", lambda _: self.save())
        self.formats = {app.t(label): mode for mode, label in EXPORT_LABELS.items()}
        self.format_menu = app.menu(app.setting_row(self.window, "Default format"), tuple(self.formats),
                                    app.t(EXPORT_LABELS[self.mode]),
                                    lambda label: self.choose_mode(self.formats[label]), width=200)
        self.format_menu.pack(side="right")
        self.quality_values = {app.t("Best available"): 0, "4K": 2160, "1080p": 1080, "720p": 720}
        self.quality_menu = app.menu(app.setting_row(self.window, "Default video quality"),
                                    tuple(self.quality_values),
                                    next(label for label, height in self.quality_values.items() if height == self.quality),
                                    self.choose_quality)
        self.quality_menu.pack(side="right")
        self.quality_menu.configure(state="disabled" if self.mode == "MP3" else "normal")
        row = app.row(self.window, pady=(0, 7))
        self.folder_label = app.label(row, private_folder(Path(self.folder)), "small", MUTED,
                                      translate=False, wraplength=230)
        self.folder_label.pack(side="left", fill="x", expand=True)
        app.button(row, "Choose folder", self.choose_folder, width=145).pack(side="right")
        self.notice = app.label(self.window, "", "small", ERROR, wraplength=430)
        self.notice.pack(fill="x", padx=20)
        footer = app.row(self.window, pady=(4, 10))
        self.save_button = app.button(footer, "Save profile", self.save, width=144, primary=True)
        self.save_button.pack(side="right")
        app.button(footer, "Cancel", self.close, width=84).pack(side="right", padx=(0, 7))
        if original:
            self.remove_button = app.button(footer, "Delete profile", self.delete, width=125, role="plain")
            self.remove_button.pack(side="left")
        self.window.deiconify()
        self.window.grab_set()
        if app.settings["motion"]:
            self.window.attributes("-alpha", .80)
            app.motion.start(self.window, "appear", .16,
                             lambda phase: self.window.attributes("-alpha", .80 + .20 * ease(phase)))
        self.window.after_idle(self.name.focus_set)
        window_theme(self.window)

    def close(self):
        self.app.popup.close()
        self.app.motion.forget(self.window)
        self.window.grab_release()
        self.window.destroy()
        self.app.profile_dialog = None

    def choose_mode(self, mode):
        self.mode = mode
        self.format_menu.configure(text=self.app.t(EXPORT_LABELS[mode]))
        self.quality_menu.configure(state="disabled" if mode == "MP3" else "normal")

    def choose_quality(self, label):
        self.quality = self.quality_values[label]

    def choose_folder(self):
        chosen = filedialog.askdirectory(parent=self.window, initialdir=self.folder)
        if chosen:
            self.folder = chosen
            self.folder_label.configure(text=private_folder(Path(chosen)))

    def delete(self):
        if not self.removing:
            self.removing = True
            self.remove_button.configure(text=self.app.t("Confirm deletion"))
            self.notice.configure(text=self.app.t("Delete this export profile?"))
            return
        if self.app.save_profile(self.original, None):
            self.close()

    def save(self):
        name = " ".join(self.name.get().split())
        if not 1 <= len(name) <= 36:
            self.notice.configure(text=self.app.t("Use a profile name with 1 to 36 characters."))
            return
        if name.casefold() in self.app.store.profiles and (
            self.original is None or name.casefold() != self.original.name.casefold()
        ):
            self.notice.configure(text=self.app.t("An export profile already uses this name."))
            return
        if self.app.save_profile(self.original, ExportProfile(name, self.mode, self.quality, self.folder)):
            self.close()
