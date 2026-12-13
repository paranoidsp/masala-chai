"""Offline star-trail stacking and timelapse export (Pillow + numpy + ffmpeg)."""
import glob, os, subprocess, tempfile, time
import numpy as np
from PIL import Image

EXTS = (".jpg", ".jpeg", ".png", ".dng.jpg")
OUT = os.path.expanduser("~/Pictures/MasalaChai")
VOUT = os.path.expanduser("~/Videos/MasalaChai")


def list_frames(folder, start=0, end=None):
    fs = sorted(f for f in glob.glob(os.path.join(folder, "*")) if f.lower().endswith(EXTS))
    return fs[start:end]


def star_trails(frames, mode="lighten", comet=0.96, progress=None):
    """mode: lighten | comet. comet = per-frame decay of older trail (0.9 short .. 0.99 long)."""
    acc = None
    for i, f in enumerate(frames):
        a = np.asarray(Image.open(f).convert("RGB"), dtype=np.float32)
        if acc is None:
            acc = a
        elif mode == "comet":
            acc = np.maximum(acc * comet, a)
        else:
            acc = np.maximum(acc, a)
        if progress:
            progress((i + 1) / len(frames))
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, time.strftime("StarTrails_%Y%m%d_%H%M%S.jpg"))
    Image.fromarray(np.clip(acc, 0, 255).astype(np.uint8)).save(path, quality=95)
    return path


def timelapse(frames, fps=24, height=1080, growing=False, progress=None):
    """Encode frames to H.264 MP4. growing=True makes a growing-trails video."""
    os.makedirs(VOUT, exist_ok=True)
    name = ("Growing_" if growing else "Timelapse_") + time.strftime("%Y%m%d_%H%M%S.mp4")
    out = os.path.join(VOUT, name)
    with tempfile.TemporaryDirectory(dir=os.path.expanduser("~/.cache") if os.path.isdir(os.path.expanduser("~/.cache")) else None) as td:
        acc = None
        for i, f in enumerate(frames):
            im = Image.open(f).convert("RGB")
            w = int(im.width * height / im.height) // 2 * 2
            im = im.resize((w, height))
            if growing:
                a = np.asarray(im, dtype=np.uint8)
                acc = a if acc is None else np.maximum(acc, a)
                im = Image.fromarray(acc)
            im.save(os.path.join(td, f"{i:06d}.jpg"), quality=92)
            if progress:
                progress((i + 1) / len(frames) * 0.8)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i",
                        os.path.join(td, "%06d.jpg"), "-c:v", "libx264", "-pix_fmt", "yuv420p", out], check=True)
    if progress:
        progress(1.0)
    return out
