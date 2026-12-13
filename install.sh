#!/bin/sh
# Install masala-chai for the current user on postmarketOS/Nura (Phosh).
set -e
here=$(cd "$(dirname "$0")" && pwd)
sudo apk add python3 py3-gobject3 gtk4.0 libadwaita gtk4-layer-shell py3-pillow py3-numpy py3-cairo ffmpeg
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
echo "Installed. Run: masala-chai  (or: masala-chai redlight toggle)"
