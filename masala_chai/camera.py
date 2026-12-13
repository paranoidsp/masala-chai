"""Camera / Star Trails capture. Stub until the 7T has a working sensor pipeline.

The OnePlus 7T mainline camss ISP is present (/dev/video0-7 msm_vfe*) but no sensor
drivers are bound yet, so capture is reported unavailable. When a libcamera/V4L2
source appears, implement capture_loop() to write frames to ~/Pictures/MasalaChai/StarTrails_<ts>/.
"""
import glob


def available():
    # a usable source would expose a V4L2 capture node whose name is not an msm_vfe ISP node
    for n in glob.glob("/sys/class/video4linux/video*/name"):
        name = open(n).read().strip()
        if not name.startswith("msm_"):
            return True
    return False
