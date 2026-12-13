"""One-time screen-off timeout extender and Insomnia lock for Phosh.

Uses org.gnome.SessionManager.Inhibit (IDLE | SUSPEND) rather than mutating
org.gnome.desktop.session idle-delay, so the system default timeout is never
touched and is always restored automatically if the daemon exits, expires,
or the phone is locked/slept via the power button.
"""
import json
import math
import os
import signal
import subprocess
import sys
import time

import gi
from gi.repository import Gio, GLib

CONF = os.path.expanduser("~/.config/masala-chai/stayawake.json")
BUS_NAME = "org.masala.Chai.StayAwake"
OBJ_PATH = "/org/masala/Chai/StayAwake"
IFACE_NAME = "org.masala.Chai.StayAwake"

# org.gnome.SessionManager.Inhibit flags:
# 4 = SUSPEND, 8 = IDLE
INHIBIT_FLAGS = 4 | 8

INTROSPECTION_XML = f"""
<node>
  <interface name="{IFACE_NAME}">
    <method name="Tap"/>
    <method name="Extend">
      <arg type="i" name="minutes" direction="in"/>
    </method>
    <method name="Insomnia"/>
    <method name="SleepNow"/>
    <method name="Cancel"/>
    <method name="GetState">
      <arg type="s" name="mode" direction="out"/>
      <arg type="i" name="remaining_sec" direction="out"/>
      <arg type="i" name="target_sec" direction="out"/>
      <arg type="i" name="added_sec" direction="out"/>
      <arg type="i" name="default_sec" direction="out"/>
    </method>
    <signal name="StateChanged">
      <arg type="s" name="mode"/>
      <arg type="i" name="remaining_sec"/>
      <arg type="i" name="target_sec"/>
      <arg type="i" name="added_sec"/>
      <arg type="i" name="default_sec"/>
    </signal>
  </interface>
</node>
"""


def _load(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def saved_step_minutes():
    val = int(_load(CONF, {}).get("step_minutes", 5))
    return max(1, min(120, val))


def save_step_minutes(minutes):
    minutes = max(1, min(120, int(minutes)))
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    with open(CONF, "w", encoding="utf-8") as f:
        json.dump({"step_minutes": minutes}, f)
    return minutes


def get_default_timeout_seconds():
    """Read GNOME/Phosh idle-delay without ever modifying it."""
    try:
        s = Gio.Settings.new("org.gnome.desktop.session")
        return int(s.get_uint("idle-delay"))
    except Exception:
        return 60


def format_duration_short(sec):
    sec = int(sec)
    if sec <= 0:
        return "Never"
    if sec < 60:
        return f"{sec}s"
    m, r = divmod(sec, 60)
    if r == 0:
        if m >= 60 and m % 60 == 0:
            return f"{m // 60}h"
        return f"{m}m"
    return f"{m}m{r}s"


def format_countdown(sec):
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _session_bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def _call_daemon(method, params=None):
    bus = _session_bus()
    return bus.call_sync(
        BUS_NAME,
        OBJ_PATH,
        IFACE_NAME,
        method,
        params,
        None,
        Gio.DBusCallFlags.NO_AUTO_START,
        2000,
        None,
    )


def get_state():
    """Return dict: mode, remaining_sec, target_sec, added_sec, default_sec."""
    try:
        res = _call_daemon("GetState")
        mode, rem, target, added, default_sec = res.unpack()
        return {
            "mode": mode,
            "remaining_sec": rem,
            "target_sec": target,
            "added_sec": added,
            "default_sec": default_sec,
        }
    except Exception:
        d = get_default_timeout_seconds()
        return {
            "mode": "idle",
            "remaining_sec": 0,
            "target_sec": d,
            "added_sec": 0,
            "default_sec": d,
        }


def _spawn_daemon(initial_action, minutes=0):
    cmd = [sys.executable, "-m", "masala_chai", "awake", "daemon", "--init", initial_action]
    if minutes:
        cmd += ["--minutes", str(int(minutes))]
    subprocess.Popen(
        cmd,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def tap():
    try:
        _call_daemon("Tap")
    except Exception:
        _spawn_daemon("tap")


def extend(minutes=0):
    minutes = int(minutes) if minutes else 0
    try:
        _call_daemon("Extend", GLib.Variant("(i)", (minutes,)))
    except Exception:
        _spawn_daemon("extend", minutes)


def insomnia():
    try:
        _call_daemon("Insomnia")
    except Exception:
        _spawn_daemon("insomnia")


def sleep_now():
    try:
        _call_daemon("SleepNow")
    except Exception:
        _lock_screen(_session_bus())


def cancel():
    try:
        _call_daemon("Cancel")
    except Exception:
        pass


def _lock_screen(bus):
    try:
        bus.call_sync(
            "org.gnome.ScreenSaver",
            "/org/gnome/ScreenSaver",
            "org.gnome.ScreenSaver",
            "Lock",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )
    except Exception:
        pass


class StayAwakeDaemon:
    def __init__(self, initial_action="extend", initial_minutes=0):
        self.initial_action = initial_action
        self.initial_minutes = int(initial_minutes or 0)
        self.loop = GLib.MainLoop()
        self.bus = _session_bus()
        try:
            self.sys_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except Exception:
            self.sys_bus = None

        self.mode = "idle"
        self.default_sec = get_default_timeout_seconds()
        self.added_sec = 0
        self.target_sec = self.default_sec
        self.deadline = 0.0

        self.inhibit_cookie = 0
        self.notif_id = 0
        self.notif_dismissed = False
        self.tick_id = 0
        self.reg_id = 0
        self.owner_id = 0
        self.subs = []
        self.sys_subs = []
        self._exiting = False

    def run(self):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._on_sig)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self._on_sig)

        self.owner_id = Gio.bus_own_name_on_connection(
            self.bus,
            BUS_NAME,
            Gio.BusNameOwnerFlags.NONE,
            self._on_name_acquired,
            self._on_name_lost,
        )
        self.loop.run()

    def _on_sig(self):
        self._dispel_and_quit()
        return False

    def _on_name_acquired(self, conn, _name):
        node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION_XML)
        self.reg_id = conn.register_object(
            OBJ_PATH,
            node.interfaces[0],
            self._handle_method_call,
            None,
            None,
        )

        # Subscribe to notification actions & close events
        self.subs.append(
            conn.signal_subscribe(
                "org.freedesktop.Notifications",
                "org.freedesktop.Notifications",
                "ActionInvoked",
                "/org/freedesktop/Notifications",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_notif_action,
            )
        )
        self.subs.append(
            conn.signal_subscribe(
                "org.freedesktop.Notifications",
                "org.freedesktop.Notifications",
                "NotificationClosed",
                "/org/freedesktop/Notifications",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_notif_closed,
            )
        )
        # Dispel on lock / screen sleep (power button)
        self.subs.append(
            conn.signal_subscribe(
                "org.gnome.ScreenSaver",
                "org.gnome.ScreenSaver",
                "ActiveChanged",
                "/org/gnome/ScreenSaver",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_screensaver_active,
            )
        )
        if self.sys_bus is not None:
            self.sys_subs.append(
                self.sys_bus.signal_subscribe(
                    "org.freedesktop.login1",
                    "org.freedesktop.login1.Manager",
                    "PrepareForSleep",
                    "/org/freedesktop/login1",
                    None,
                    Gio.DBusSignalFlags.NONE,
                    self._on_prepare_for_sleep,
                )
            )

        if self.initial_action == "insomnia":
            self._do_insomnia()
        elif self.initial_action in ("tap", "extend"):
            self._do_extend(self.initial_minutes)

    def _on_name_lost(self, _conn, _name):
        # Another daemon instance already owns the bus name: forward our initial action and exit.
        if not self._exiting and self.mode == "idle":
            try:
                if self.initial_action == "insomnia":
                    _call_daemon("Insomnia")
                elif self.initial_action == "tap":
                    _call_daemon("Tap")
                elif self.initial_action == "extend":
                    _call_daemon("Extend", GLib.Variant("(i)", (self.initial_minutes,)))
            except Exception:
                pass
        self._cleanup_and_quit()

    def _handle_method_call(self, _conn, _sender, _path, _iface, method, params, inv):
        if method == "Tap":
            if self.mode == "insomnia":
                inv.return_value(None)
                self._dispel_and_quit()
                return
            self._do_extend(0)
            inv.return_value(None)
        elif method == "Extend":
            (minutes,) = params.unpack()
            self._do_extend(minutes)
            inv.return_value(None)
        elif method == "Insomnia":
            self._do_insomnia()
            inv.return_value(None)
        elif method == "SleepNow":
            inv.return_value(None)
            self._dispel_and_sleep()
        elif method == "Cancel":
            inv.return_value(None)
            self._dispel_and_quit()
        elif method == "GetState":
            rem = self._remaining_sec()
            inv.return_value(
                GLib.Variant("(siiii)", (self.mode, rem, self.target_sec, self.added_sec, self.default_sec))
            )
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", f"Unknown method {method}")

    def _acquire_inhibit(self, reason):
        if self.inhibit_cookie:
            return
        try:
            res = self.bus.call_sync(
                "org.gnome.SessionManager",
                "/org/gnome/SessionManager",
                "org.gnome.SessionManager",
                "Inhibit",
                GLib.Variant("(susu)", ("org.masala.Chai", 0, reason, INHIBIT_FLAGS)),
                GLib.VariantType("(u)"),
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            (self.inhibit_cookie,) = res.unpack()
        except Exception:
            self.inhibit_cookie = 0

    def _release_inhibit(self):
        if not self.inhibit_cookie:
            return
        cookie = self.inhibit_cookie
        self.inhibit_cookie = 0
        try:
            self.bus.call_sync(
                "org.gnome.SessionManager",
                "/org/gnome/SessionManager",
                "org.gnome.SessionManager",
                "Uninhibit",
                GLib.Variant("(u)", (cookie,)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
        except Exception:
            pass

    def _remaining_sec(self):
        if self.mode == "insomnia":
            return -1
        if self.mode != "extended":
            return 0
        return max(0, int(math.ceil(self.deadline - time.monotonic())))

    def _emit_state(self):
        try:
            self.bus.emit_signal(
                None,
                OBJ_PATH,
                IFACE_NAME,
                "StateChanged",
                GLib.Variant(
                    "(siiii)",
                    (self.mode, self._remaining_sec(), self.target_sec, self.added_sec, self.default_sec),
                ),
            )
        except Exception:
            pass

    def _do_extend(self, minutes=0):
        step_min = int(minutes) if minutes and int(minutes) > 0 else saved_step_minutes()
        step_sec = step_min * 60
        now = time.monotonic()

        if self.mode != "extended":
            self.default_sec = get_default_timeout_seconds()
            self.added_sec = step_sec
            self.target_sec = self.default_sec + self.added_sec
            self.deadline = now + self.target_sec
            self.mode = "extended"
        else:
            self.added_sec += step_sec
            self.target_sec = self.default_sec + self.added_sec
            self.deadline = max(now, self.deadline) + step_sec

        self._acquire_inhibit("Masala Chai: screen timeout extended")
        self.notif_dismissed = False
        self._start_tick()
        self._update_notification(force=True)
        self._emit_state()

    def _do_insomnia(self):
        self._stop_tick()
        if self.mode == "idle":
            self.default_sec = get_default_timeout_seconds()
        self.mode = "insomnia"
        self.added_sec = 0
        self.target_sec = 0
        self.deadline = 0.0
        self._acquire_inhibit("Masala Chai: Insomnia active")
        self.notif_dismissed = False
        self._update_notification(force=True)
        self._emit_state()

    def _start_tick(self):
        if not self.tick_id:
            self.tick_id = GLib.timeout_add_seconds(1, self._on_tick)

    def _stop_tick(self):
        if self.tick_id:
            GLib.source_remove(self.tick_id)
            self.tick_id = 0

    def _on_tick(self):
        if self.mode != "extended":
            self.tick_id = 0
            return False
        rem = self._remaining_sec()
        if rem <= 0:
            self.tick_id = 0
            self._dispel_and_quit()
            return False
        self._update_notification(force=False)
        self._emit_state()
        return True

    def _update_notification(self, force=False):
        if self.notif_dismissed and not force:
            return
        if self.mode == "extended":
            rem = self._remaining_sec()
            title = f"Screen off in {format_countdown(rem)}"
            base_txt = format_duration_short(self.default_sec)
            add_txt = format_duration_short(self.added_sec)
            body = f"Extended by +{add_txt} (default {base_txt}). Resets on lock."
            actions = ["sleep", "Sleep", "insomnia", "Insomnia"]
            icon = "preferences-system-time-symbolic"
        elif self.mode == "insomnia":
            title = "Insomnia active"
            body = "Screen sleep prevented until locked."
            actions = ["sleep", "Sleep"]
            icon = "weather-clear-night-symbolic"
        else:
            return

        hints = {
            "resident": GLib.Variant("b", True),
            "suppress-sound": GLib.Variant("b", True),
            "category": GLib.Variant("s", "device"),
            "desktop-entry": GLib.Variant("s", "masala-chai"),
        }
        try:
            res = self.bus.call_sync(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "Notify",
                GLib.Variant(
                    "(susssasa{sv}i)",
                    ("Masala Chai", self.notif_id, icon, title, body, actions, hints, 0),
                ),
                GLib.VariantType("(u)"),
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            (self.notif_id,) = res.unpack()
        except Exception:
            pass

    def _close_notification(self):
        if not self.notif_id:
            return
        nid = self.notif_id
        self.notif_id = 0
        try:
            self.bus.call_sync(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "CloseNotification",
                GLib.Variant("(u)", (nid,)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
        except Exception:
            pass

    def _on_notif_action(self, _conn, _sender, _path, _iface, _signal, params):
        nid, action_key = params.unpack()
        if nid != self.notif_id:
            return
        if action_key == "sleep":
            self._dispel_and_sleep()
        elif action_key == "insomnia":
            self._do_insomnia()

    def _on_notif_closed(self, _conn, _sender, _path, _iface, _signal, params):
        nid, reason = params.unpack()
        if nid == self.notif_id:
            self.notif_id = 0
            # reason 2 = dismissed by user
            if reason == 2:
                self.notif_dismissed = True

    def _on_screensaver_active(self, _conn, _sender, _path, _iface, _signal, params):
        (active,) = params.unpack()
        if active:
            self._dispel_and_quit()

    def _on_prepare_for_sleep(self, _conn, _sender, _path, _iface, _signal, params):
        (sleeping,) = params.unpack()
        if sleeping:
            self._dispel_and_quit()

    def _dispel_common(self):
        self._stop_tick()
        self.mode = "idle"
        self.added_sec = 0
        self.target_sec = self.default_sec
        self.deadline = 0.0
        self._release_inhibit()
        self._close_notification()
        self._emit_state()

    def _dispel_and_sleep(self):
        if self._exiting:
            return
        self._exiting = True
        self._dispel_common()
        _lock_screen(self.bus)
        self._cleanup_and_quit()

    def _dispel_and_quit(self):
        if self._exiting:
            return
        self._exiting = True
        self._dispel_common()
        self._cleanup_and_quit()

    def _cleanup_and_quit(self):
        self._stop_tick()
        for sid in self.subs:
            try:
                self.bus.signal_unsubscribe(sid)
            except Exception:
                pass
        self.subs.clear()
        if self.sys_bus is not None:
            for sid in self.sys_subs:
                try:
                    self.sys_bus.signal_unsubscribe(sid)
                except Exception:
                    pass
            self.sys_subs.clear()
        if self.reg_id:
            try:
                self.bus.unregister_object(self.reg_id)
            except Exception:
                pass
            self.reg_id = 0
        if self.owner_id:
            try:
                Gio.bus_unown_name(self.owner_id)
            except Exception:
                pass
            self.owner_id = 0
        try:
            self.bus.flush_sync(None)
        except Exception:
            pass
        self.loop.quit()


def run_daemon(initial_action="extend", initial_minutes=0):
    StayAwakeDaemon(initial_action=initial_action, initial_minutes=initial_minutes).run()
