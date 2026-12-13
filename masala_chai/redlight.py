"""Red light filter for Phosh/phoc (Wayland), modeled after Android Twilight.

Uses a click-through gtk4-layer-shell OVERLAY surface (phoc/DSI has no
wlr_gamma_control_v1 support, so gammastep cannot be used).

Key fixes:
- Preloads libgtk4-layer-shell.so.0 before Python imports libwayland-client,
  which gtk4-layer-shell requires in order to hook Wayland surface creation.
- Forces GSK_RENDERER=cairo for the flat overlay surface (avoids Adreno 640
  Mesa GL overhead/faults).
- Re-applies an empty input region on map and every surface layout so touches
  and pointer events always pass straight through (including across rotation).
- Updates live via SIGUSR1 on config changes (no process restart / flicker).
"""
import ctypes.util
import json
import os
import signal
import subprocess
import sys

RT = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
STATE = os.path.join(RT, "masala-chai-redlight.json")
CONF = os.path.expanduser("~/.config/masala-chai/redlight.json")

DEFAULT_TEMP = 1500      # Kelvin (1000..4000)
DEFAULT_INTENSITY = 45   # % tint strength (0..100)
DEFAULT_DIM = 20         # % screen dim (0..85)

TEMP_MIN, TEMP_MAX = 1000, 4000
INTENSITY_MIN, INTENSITY_MAX = 0, 100
DIM_MIN, DIM_MAX = 0, 85

# Twilight-style presets: (key, label, temp_k, intensity, dim)
PRESETS = [
    ("twilight", "Twilight", 1500, 45, 20),
    ("candle", "Candle", 2400, 35, 10),
    ("astro", "Astro Red", 1000, 75, 45),
    ("dim", "Extra Dim", 2700, 10, 60),
]

# Smooth Kelvin-to-RGB stops (1000K is pure red for dark adaptation)
_KELVIN_STOPS = (
    (1000, (255, 0, 0)),
    (1500, (255, 45, 0)),
    (2000, (255, 100, 0)),
    (2700, (255, 160, 48)),
    (3500, (255, 200, 120)),
    (4000, (255, 218, 155)),
)


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return dict(default)


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _clamp(val, lo, hi, default):
    try:
        v = int(round(float(val)))
    except Exception:
        return default
    return max(lo, min(hi, v))


def load_config():
    raw = _load_json(CONF, {})
    return {
        "temp": _clamp(raw.get("temp", DEFAULT_TEMP), TEMP_MIN, TEMP_MAX, DEFAULT_TEMP),
        "intensity": _clamp(raw.get("intensity", DEFAULT_INTENSITY), INTENSITY_MIN, INTENSITY_MAX, DEFAULT_INTENSITY),
        "dim": _clamp(raw.get("dim", DEFAULT_DIM), DIM_MIN, DIM_MAX, DEFAULT_DIM),
    }


def save_config(temp=None, intensity=None, dim=None):
    cfg = load_config()
    if temp is not None:
        cfg["temp"] = _clamp(temp, TEMP_MIN, TEMP_MAX, DEFAULT_TEMP)
    if intensity is not None:
        cfg["intensity"] = _clamp(intensity, INTENSITY_MIN, INTENSITY_MAX, DEFAULT_INTENSITY)
    if dim is not None:
        cfg["dim"] = _clamp(dim, DIM_MIN, DIM_MAX, DEFAULT_DIM)
    _save_json(CONF, cfg)
    return cfg


def saved_intensity():
    return load_config()["intensity"]


def save_intensity(v):
    return save_config(intensity=v)["intensity"]


def kelvin_to_rgb(temp_k):
    t = max(TEMP_MIN, min(TEMP_MAX, int(round(temp_k))))
    for i in range(len(_KELVIN_STOPS) - 1):
        k0, c0 = _KELVIN_STOPS[i]
        k1, c1 = _KELVIN_STOPS[i + 1]
        if k0 <= t <= k1:
            f = (t - k0) / float(k1 - k0)
            return (
                int(round(c0[0] + (c1[0] - c0[0]) * f)),
                int(round(c0[1] + (c1[1] - c0[1]) * f)),
                int(round(c0[2] + (c1[2] - c0[2]) * f)),
            )
    return _KELVIN_STOPS[-1][1]


def compute_rgba(temp_k, intensity, dim):
    """Composite black dimming over warm color tint (Twilight model)."""
    r, g, b = kelvin_to_rgb(temp_k)
    a_tint = max(0.0, min(1.0, intensity / 100.0)) * 0.72
    a_dim = max(0.0, min(0.85, dim / 100.0)) * 0.85
    a_out = a_dim + a_tint * (1.0 - a_dim)
    if a_out <= 0.001:
        return (0, 0, 0, 0.0)
    scale = (a_tint * (1.0 - a_dim)) / a_out
    return (
        int(round(r * scale)),
        int(round(g * scale)),
        int(round(b * scale)),
        round(a_out, 3),
    )


def _find_layer_shell_lib():
    for candidate in (
        "/usr/lib/libgtk4-layer-shell.so.0",
        "/usr/lib/libgtk4-layer-shell.so",
        "/usr/lib64/libgtk4-layer-shell.so.0",
        "/usr/lib64/libgtk4-layer-shell.so",
    ):
        if os.path.exists(candidate):
            return candidate
    found = ctypes.util.find_library("gtk4-layer-shell")
    return found or "libgtk4-layer-shell.so.0"


def _daemon_env():
    env = os.environ.copy()
    lib = _find_layer_shell_lib()
    cur = env.get("LD_PRELOAD", "")
    parts = [p for p in cur.split(":") if p]
    if not any("gtk4-layer-shell" in p for p in parts):
        parts.insert(0, lib)
    env["LD_PRELOAD"] = ":".join(parts)
    env.setdefault("GSK_RENDERER", "cairo")
    return env


def running_pid():
    pid = _load_json(STATE, {}).get("pid")
    if pid:
        try:
            os.kill(int(pid), 0)
            return int(pid)
        except OSError:
            pass
    return None


def is_on():
    return running_pid() is not None


def notify_reload():
    pid = running_pid()
    if pid:
        try:
            os.kill(pid, signal.SIGUSR1)
            return True
        except OSError:
            pass
    return False


def off():
    pid = running_pid()
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    try:
        os.remove(STATE)
    except OSError:
        pass


def on(intensity=None, temp=None, dim=None):
    """Start the filter, or update it live if already running."""
    cfg = save_config(temp=temp, intensity=intensity, dim=dim)
    if notify_reload():
        _save_json(STATE, {"pid": running_pid(), **cfg})
        return cfg
    off()
    p = subprocess.Popen(
        [sys.executable, "-m", "masala_chai", "redlight", "daemon"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=_daemon_env(),
    )
    _save_json(STATE, {"pid": p.pid, **cfg})
    return cfg


def update(temp=None, intensity=None, dim=None):
    """Save settings and push live to the running overlay if active."""
    cfg = save_config(temp=temp, intensity=intensity, dim=dim)
    if notify_reload():
        _save_json(STATE, {"pid": running_pid(), **cfg})
    return cfg


def toggle():
    if is_on():
        off()
    else:
        on()


def daemon(intensity=None):
    """Run overlay in foreground until SIGTERM; reload config on SIGUSR1."""
    if intensity is not None:
        save_config(intensity=intensity)
    # Ensure libgtk4-layer-shell is preloaded before libwayland-client is loaded
    if "gtk4-layer-shell" not in os.environ.get("LD_PRELOAD", ""):
        env = _daemon_env()
        os.execvpe(sys.executable, [sys.executable, "-m", "masala_chai", "redlight", "daemon"], env)
    overlay()


def overlay():
    import cairo
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell as LS

    app = Gtk.Application(application_id="org.masala.Chai.RedLight")
    css = Gtk.CssProvider()

    def apply_css():
        cfg = load_config()
        r, g, b, a = compute_rgba(cfg["temp"], cfg["intensity"], cfg["dim"])
        rule = (
            "window.masala-redlight, window.masala-redlight > * {"
            f" background-color: rgba({r}, {g}, {b}, {a:.3f});"
            " background-image: none;"
            " border: none;"
            " border-radius: 0;"
            " box-shadow: none;"
            "}"
        )
        css.load_from_data(rule.encode("utf-8"))
        return True

    def on_term():
        app.quit()
        return False

    def on_reload():
        apply_css()
        return True

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, on_term)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, on_term)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, on_reload)

    def clear_input_region(surface, *_args):
        if surface is not None:
            surface.set_input_region(cairo.Region())

    def activate(a):
        w = Gtk.Window(application=a)
        w.set_decorated(False)
        w.set_can_focus(False)
        w.set_focusable(False)
        w.set_can_target(False)

        LS.init_for_window(w)
        LS.set_namespace(w, "masala-chai-redlight")
        LS.set_layer(w, LS.Layer.OVERLAY)
        LS.set_exclusive_zone(w, -1)
        LS.set_keyboard_mode(w, LS.KeyboardMode.NONE)
        for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
            LS.set_anchor(w, edge, True)

        display = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )
        w.add_css_class("masala-redlight")
        apply_css()

        def on_map(_widget):
            surf = w.get_surface()
            if surf is not None:
                clear_input_region(surf)
                surf.connect("layout", clear_input_region)

        w.connect("map", on_map)
        w.present()
        clear_input_region(w.get_surface())

    app.connect("activate", activate)
    app.run([])
