import argparse, sys
from . import redlight, stack, __version__

p = argparse.ArgumentParser(prog="masala-chai", description="Offline astro toolkit for the OnePlus 7T on Linux")
sub = p.add_subparsers(dest="cmd")
r = sub.add_parser("redlight", help="red light filter")
r.add_argument("action", nargs="?", default="toggle", choices=["on", "off", "toggle", "status", "daemon"])
r.add_argument("level", nargs="?", type=int)
st = sub.add_parser("stack", help="star trails from a folder")
st.add_argument("folder"); st.add_argument("--mode", default="lighten", choices=["lighten", "comet"]); st.add_argument("--comet", type=float, default=0.96)
tl = sub.add_parser("timelapse", help="MP4 from a folder")
tl.add_argument("folder"); tl.add_argument("--fps", type=int, default=24); tl.add_argument("--height", type=int, default=1080); tl.add_argument("--growing", action="store_true")
sub.add_parser("version")
a = p.parse_args()

if a.cmd == "redlight":
    if a.action == "daemon": redlight.daemon(a.level or 55)
    elif a.action == "on": redlight.on(a.level)
    elif a.action == "off": redlight.off()
    elif a.action == "status": print("on" if redlight.is_on() else "off")
    else: redlight.toggle()
elif a.cmd == "stack":
    print(stack.star_trails(stack.list_frames(a.folder), a.mode, a.comet))
elif a.cmd == "timelapse":
    print(stack.timelapse(stack.list_frames(a.folder), a.fps, a.height, a.growing))
elif a.cmd == "version":
    print(__version__)
else:
    from .app import main
    sys.exit(main())
