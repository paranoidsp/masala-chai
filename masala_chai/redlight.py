"""Red light filter for Phosh/phoc (Wayland).

Click-through layer-shell overlay (phoc has no gamma-control, so gammastep can't be used).
State lives in $XDG_RUNTIME_DIR/masala-chai-redlight.json; the filter runs as a
detached `masala-chai redlight --daemon` process so the CLI can toggle it.
"""
import json, os, signal, subprocess, sys, shutil

RT = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
STATE = os.path.join(RT, "masala-chai-redlight.json")
CONF = os.path.expanduser("~/.config/masala-chai/redlight.json")


def _load(p, d):
    try:
        return json.load(open(p))
    except Exception:
        return d


def saved_intensity():
    return int(_load(CONF, {}).get("intensity", 55))


def save_intensity(v):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    json.dump({"intensity": int(v)}, open(CONF, "w"))


def running_pid():
    pid = _load(STATE, {}).get("pid")
    if pid:
        try:
            os.kill(pid, 0)
            return pid
        except OSError:
            pass
    return None


def is_on():
    return running_pid() is not None


def off():
    pid = running_pid()
    if pid:
        os.kill(pid, signal.SIGTERM)
    try:
        os.remove(STATE)
    except OSError:
        pass


def on(intensity=None):
    """Start (or restart) the filter. intensity 10-90 (% of dimming)."""
    off()
    if intensity is None:
        intensity = saved_intensity()
    intensity = max(10, min(90, int(intensity)))
    save_intensity(intensity)
    p = subprocess.Popen([sys.executable, "-m", "masala_chai", "redlight", "daemon", str(intensity)],
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    json.dump({"pid": p.pid, "intensity": intensity}, open(STATE, "w"))


def toggle():
    if is_on():
        off()
    else:
        on()


def daemon(intensity):
    """Run in foreground until SIGTERM."""
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    overlay(intensity)


def overlay(intensity):
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk, Gtk4LayerShell as LS, Gdk, GLib
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: sys.exit(0))

    def activate(app):
        w = Gtk.Window(application=app)
        LS.init_for_window(w)
        LS.set_layer(w, LS.Layer.OVERLAY)
        LS.set_exclusive_zone(w, -1)
        LS.set_keyboard_mode(w, LS.KeyboardMode.NONE)
        for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(w, e, True)
        css = Gtk.CssProvider()
        css.load_from_data(f"window.red {{ background: rgba(200,0,0,{0.3+intensity/100*0.65:.2f}); }}".encode())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 800)
        w.add_css_class("red")
        w.present()
        # click-through: empty input region
        import cairo  # noqa
        surf = w.get_surface()
        if surf:
            surf.set_input_region(cairo.Region())

    app = Gtk.Application(application_id="org.masala.Chai.RedLight")
    app.connect("activate", activate)
    app.run([])
