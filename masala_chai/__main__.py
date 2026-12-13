import argparse, json, sys
from . import redlight, stack, stayawake, __version__

p = argparse.ArgumentParser(prog="masala-chai", description="Offline astro toolkit for the OnePlus 7T on Linux")
sub = p.add_subparsers(dest="cmd")

r = sub.add_parser("redlight", help="Twilight-style red light filter")
r.add_argument("action", nargs="?", default="toggle", choices=["on", "off", "toggle", "status", "daemon"])
r.add_argument("level", nargs="?", type=int)
r.add_argument("--temp", type=int, default=None, help="Color temperature in Kelvin (1000-4000)")
r.add_argument("--intensity", type=int, default=None, help="Tint intensity 0-100")
r.add_argument("--dim", type=int, default=None, help="Screen dim 0-85")

aw = sub.add_parser("awake", help="one-time screen timeout extender & insomnia")
aw.add_argument("action", nargs="?", default="status",
                choices=["tap", "extend", "insomnia", "sleep", "cancel", "status", "step", "daemon"])
aw.add_argument("value", nargs="?", type=int)
aw.add_argument("--init", default="extend", choices=["tap", "extend", "insomnia"])
aw.add_argument("--minutes", type=int, default=0)

st = sub.add_parser("stack", help="star trails from a folder")
st.add_argument("folder"); st.add_argument("--mode", default="lighten", choices=["lighten", "comet"]); st.add_argument("--comet", type=float, default=0.96)
tl = sub.add_parser("timelapse", help="MP4 from a folder")
tl.add_argument("folder"); tl.add_argument("--fps", type=int, default=24); tl.add_argument("--height", type=int, default=1080); tl.add_argument("--growing", action="store_true")
sub.add_parser("version")
a = p.parse_args()

if a.cmd == "redlight":
    if a.action == "daemon":
        redlight.daemon(a.level)
    elif a.action == "on":
        inten = a.intensity if a.intensity is not None else a.level
        redlight.on(intensity=inten, temp=a.temp, dim=a.dim)
    elif a.action == "off":
        redlight.off()
    elif a.action == "status":
        print("on" if redlight.is_on() else "off")
    else:
        redlight.toggle()
elif a.cmd == "awake":
    if a.action == "daemon":
        stayawake.run_daemon(a.init, a.minutes)
    elif a.action == "tap":
        stayawake.tap()
    elif a.action == "extend":
        stayawake.extend(a.minutes or a.value or 0)
    elif a.action == "insomnia":
        stayawake.insomnia()
    elif a.action == "sleep":
        stayawake.sleep_now()
    elif a.action == "cancel":
        stayawake.cancel()
    elif a.action == "step":
        if a.value is not None:
            print(stayawake.save_step_minutes(a.value))
        else:
            print(stayawake.saved_step_minutes())
    else:
        print(json.dumps(stayawake.get_state()))
elif a.cmd == "stack":
    print(stack.star_trails(stack.list_frames(a.folder), a.mode, a.comet))
elif a.cmd == "timelapse":
    print(stack.timelapse(stack.list_frames(a.folder), a.fps, a.height, a.growing))
elif a.cmd == "version":
    print(__version__)
else:
    from .app import main
    sys.exit(main())
