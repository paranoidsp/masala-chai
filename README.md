# Masala Chai

Linux (postmarketOS/Nura + Phosh) take on [paranoidsp/chai](https://github.com/paranoidsp/chai) for the OnePlus 7T.

- **Red Light Filter** — night-vision tint (click-through layer-shell overlay), intensity 10–90%. `masala-chai redlight on|off|toggle`.
- **Stack & Timelapse** — star trails (Lighten / Comet) and H.264 timelapse / growing-trails MP4 from a frame folder.
- **Star Trails camera** — stub; 7T mainline has no sensor drivers yet (`camera.py` reports availability).

Install: `./install.sh`. CLI: `masala-chai stack DIR`, `masala-chai timelapse DIR --fps 24`.
MIT licensed.
