import threading
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, GLib
from . import redlight, stack, camera, __version__


TOOLS = [
    ("redlight", "Red Light", "night-light-symbolic", True),
    ("stack", "Stack & Timelapse", "emblem-videos-symbolic", True),
    ("camera", "Star Trails", "camera-photo-symbolic", camera.available()),
]


class Win(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Masala Chai", default_width=360, default_height=720)
        self.frames = []
        self.nav = Adw.NavigationView()
        self.set_content(self.nav)
        self.nav.add(self.home_page())

    def tool_page(self, tag, title, build):
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()
        build(page)
        tv.set_content(page)
        return Adw.NavigationPage(child=tv, title=title, tag=tag)

    def home_page(self):
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        hb.set_title_widget(Adw.WindowTitle(title="Masala Chai", subtitle=f"v{__version__}"))
        tv.add_top_bar(hb)
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                           max_children_per_line=3, row_spacing=12, column_spacing=12, margin_top=18,
                           margin_bottom=18, margin_start=18, margin_end=18, valign=Gtk.Align.START)
        for tag, title, icon, enabled in TOOLS:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=18, margin_bottom=18)
            img = Gtk.Image.new_from_icon_name(icon)
            img.set_pixel_size(48)
            lbl = Gtk.Label(label=title, wrap=True, justify=Gtk.Justification.CENTER)
            box.append(img); box.append(lbl)
            if not enabled:
                lbl.set_label(title + "\n(unsupported)")
            btn = Gtk.Button(child=box, sensitive=enabled)
            btn.add_css_class("card")
            btn.connect("clicked", lambda _b, t=tag: self.open_tool(t))
            grid.append(btn)
        sc = Gtk.ScrolledWindow(child=grid)
        tv.set_content(sc)
        return Adw.NavigationPage(child=tv, title="Masala Chai", tag="home")

    def open_tool(self, tag):
        if tag == "redlight":
            self.nav.push(self.tool_page(tag, "Red Light", self.build_redlight))
        elif tag == "stack":
            self.nav.push(self.tool_page(tag, "Stack & Timelapse", self.build_stack))

    def build_redlight(self, page):
        g = Adw.PreferencesGroup(description="Night-vision tint that keeps your dark adaptation")
        page.add(g)
        self.sw = Adw.SwitchRow(title="Enabled", active=redlight.is_on())
        self.sw.connect("notify::active", self.on_sw)
        g.add(self.sw)
        row = Adw.ActionRow(title="Intensity")
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 10, 90, 5)
        self.scale.set_value(redlight.saved_intensity())
        self.scale.set_hexpand(True)
        self.scale.set_size_request(160, -1)
        self.scale.connect("value-changed", self.on_scale)
        row.add_suffix(self.scale)
        g.add(row)

    def build_stack(self, page):
        g = Adw.PreferencesGroup(description="Combine existing frames offline")
        page.add(g)
        self.folder_row = Adw.ActionRow(title="Frames folder", subtitle="None selected")
        b = Gtk.Button(label="Choose", valign=Gtk.Align.CENTER)
        b.connect("clicked", self.choose)
        self.folder_row.add_suffix(b)
        g.add(self.folder_row)
        self.fps = Adw.ComboRow(title="Frame rate", model=Gtk.StringList.new(["15", "24", "30", "60"]), selected=1)
        g.add(self.fps)
        self.res = Adw.ComboRow(title="Resolution", model=Gtk.StringList.new(["1080p", "4K"]))
        g.add(self.res)
        self.trail_mode = Adw.ComboRow(title="Trail blend", model=Gtk.StringList.new(["Lighten", "Comet short", "Comet medium", "Comet long"]))
        g.add(self.trail_mode)
        for label, fn in (("Star Trails (JPG)", self.do_trails), ("Timelapse (MP4)", self.do_tl), ("Growing Trails (MP4)", self.do_grow)):
            btn = Gtk.Button(label=label, margin_top=6)
            btn.connect("clicked", lambda _b, fn=fn: fn())
            g.add(btn)
        self.status = Gtk.Label(label="", wrap=True, margin_top=8)
        g.add(self.status)

    def on_sw(self, sw, _p):
        redlight.on(self.scale.get_value()) if sw.get_active() else redlight.off()

    def on_scale(self, s):
        redlight.save_intensity(s.get_value())
        if redlight.is_on():
            redlight.on(s.get_value())

    def choose(self, _b):
        d = Gtk.FileDialog()
        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            self.frames = stack.list_frames(f.get_path())
            self.folder_row.set_subtitle(f"{f.get_path()} ({len(self.frames)} frames)")
        d.select_folder(self, None, done)

    def run(self, fn):
        if not self.frames:
            self.status.set_text("Choose a folder with frames first")
            return
        self.status.set_text("Working…")
        def work():
            try:
                out = fn()
                GLib.idle_add(self.status.set_text, f"Saved {out}")
            except Exception as e:
                GLib.idle_add(self.status.set_text, f"Error: {e}")
        threading.Thread(target=work, daemon=True).start()

    def do_trails(self):
        i = self.trail_mode.get_selected()
        mode, c = [("lighten", 1), ("comet", .92), ("comet", .96), ("comet", .985)][i]
        self.run(lambda: stack.star_trails(self.frames, mode, c))

    def _h(self):
        return 1080 if self.res.get_selected() == 0 else 2160

    def _fps(self):
        return [15, 24, 30, 60][self.fps.get_selected()]

    def do_tl(self):
        self.run(lambda: stack.timelapse(self.frames, self._fps(), self._h()))

    def do_grow(self):
        self.run(lambda: stack.timelapse(self.frames, self._fps(), self._h(), growing=True))


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="org.masala.Chai")

    def do_activate(self):
        (self.props.active_window or Win(self)).present()


def main():
    return App().run([])
