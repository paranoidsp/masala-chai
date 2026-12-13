#!/bin/sh
# Install masala-chai for the current user on postmarketOS/Nura (Phosh).
set -e
here=$(cd "$(dirname "$0")" && pwd)
sudo apk add --no-interactive python3 py3-gobject3 gtk4.0 libadwaita gtk4-layer-shell py3-pillow py3-numpy py3-cairo ffmpeg gcc pkgconf gtk+3.0-dev
lib=$HOME/.local/share/masala-chai
mkdir -p "$lib" "$HOME/.local/bin" "$HOME/.local/share/applications"
rm -rf "$lib/masala_chai"; cp -r "$here/masala_chai" "$lib/"
cat > "$HOME/.local/bin/masala-chai" <<EOF
#!/bin/sh
PYTHONPATH=$lib exec python3 -m masala_chai "\$@"
EOF
chmod +x "$HOME/.local/bin/masala-chai"
cp "$here"/data/*.desktop "$HOME/.local/share/applications/"
sed -i "s|Exec=masala-chai|Exec=$HOME/.local/bin/masala-chai|" "$HOME"/.local/share/applications/masala-chai*.desktop

# Build and install Phosh Quick Settings + Status Icon plugins for Stay Awake
if [ -d /usr/lib/phosh/plugins ] && [ -d "$here/phosh-plugin" ]; then
    CFLAGS=$(pkg-config --cflags gtk+-3.0 gio-2.0)
    LIBS=$(pkg-config --libs gtk+-3.0 gio-2.0)
    gcc -shared -fPIC -O2 -Wall $CFLAGS \
        "$here/phosh-plugin/masala-chai-awake-qs.c" \
        -o "$here/phosh-plugin/libphosh-plugin-masala-chai-awake-quick-setting.so" $LIBS
    gcc -shared -fPIC -O2 -Wall $CFLAGS \
        "$here/phosh-plugin/masala-chai-awake-si.c" \
        -o "$here/phosh-plugin/libphosh-plugin-masala-chai-awake-status-icon.so" $LIBS
    sudo install -m 755 \
        "$here/phosh-plugin/libphosh-plugin-masala-chai-awake-quick-setting.so" \
        "$here/phosh-plugin/libphosh-plugin-masala-chai-awake-status-icon.so" \
        /usr/lib/phosh/plugins/
    sudo install -m 644 \
        "$here/phosh-plugin/masala-chai-awake-quick-setting.plugin" \
        "$here/phosh-plugin/masala-chai-awake-status-icon.plugin" \
        /usr/lib/phosh/plugins/
    rm -f "$here/phosh-plugin"/*.so

    # Enable plugins in Phosh (preserving existing enabled plugins)
    python3 - <<'PY'
import gi
from gi.repository import Gio
s = Gio.Settings.new("mobi.phosh.shell.plugins")
for key, pid in (
    ("quick-settings", "masala-chai-awake-quick-setting"),
    ("status-icons", "masala-chai-awake-status-icon"),
):
    cur = list(s.get_strv(key))
    if pid not in cur:
        cur.append(pid)
        s.set_strv(key, cur)
PY
fi

echo "Installed. Run: masala-chai  (or: masala-chai redlight toggle | masala-chai awake tap)"
