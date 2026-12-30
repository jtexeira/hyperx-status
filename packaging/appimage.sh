# shellcheck shell=bash
# Sourced by build.sh. Copies Debian 12's Python and libraries into an AppImage, so the
# result runs on any x86_64 distribution with glibc 2.36 or newer.
APPIMAGETOOL_SHA=ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0
RUNTIME_SHA=2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -qqy --no-install-recommends curl ca-certificates file python3 python3-gi python3-cairo \
    python3-pyudev gir1.2-dbusmenu-glib-0.4 pulseaudio-utils libudev1 >/dev/null

app=$tools/AppDir
lib=$app/usr/lib
types=$lib/girepository-1.0
mkdir -p "$app/usr/bin" "$types" "$app/usr/share/hyperx-status"

cp hyperx.py hyperx-tray.py hyperx-status.py packaging/70-hyperx-cloud3.rules "$app/usr/share/hyperx-status/"
cp packaging/hyperx-status.desktop "$app/"
cp assets/icon.svg "$app/hyperx-status.svg"
ln -s hyperx-status.svg "$app/.DirIcon"
install -m 755 packaging/AppRun "$app/AppRun"
install -Dm644 LICENSE "$app/usr/share/doc/hyperx-status/copyright"

# Python, its standard library and the three modules we import
py=$(python3 -c 'import sys; print("python%d.%d" % sys.version_info[:2])')
cp "/usr/bin/$py" "$app/usr/bin/python3"
cp /usr/bin/pactl "$app/usr/bin/"
tar -C /usr/lib --exclude=__pycache__ --exclude="$py"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data} \
    --exclude="$py/config-*" --exclude="$py/sitecustomize.py" -cf - "$py" | tar -C "$lib" -xf -
# Debian's Python looks for modules here, not in site-packages
tar -C /usr/lib --exclude=__pycache__ -cf - python3/dist-packages/{gi,cairo,pyudev} | tar -C "$lib" -xf -

multi=/usr/lib/x86_64-linux-gnu
for name in GLib-2.0 GObject-2.0 GModule-2.0 Gio-2.0 Dbusmenu-0.4; do
    cp "$(find $multi/girepository-1.0 /usr/lib/girepository-1.0 -name "$name.typelib" 2>/dev/null | head -1)" "$types/"
done

# Every shared library those need, except glibc, which must come from the host.
# The typelibs and pyudev load these four by name, so ldd cannot see them.
roots=("$multi"/lib{dbusmenu-glib.so.4,gio-2.0.so.0,gmodule-2.0.so.0,udev.so.1})
mapfile -t binaries < <(find "$app/usr/bin" "$lib/$py" "$lib/python3" -type f \( -name '*.so' -o -path '*/bin/*' \))
{
    printf '%s\n' "${roots[@]}"
    ldd "${roots[@]}" "${binaries[@]}" | awk '$2 == "=>" && $3 ~ /^\// {print $3}'
} | sort -u | grep -vE '/(libc|libm|libdl|librt|libpthread|libresolv|libutil)\.so' | while read -r so; do
    cp -Ln "$so" "$lib/"
    # Licence texts of what we ship
    pkg=$( { dpkg -S "$(readlink -f "$so")" || dpkg -S "*/$(basename "$(readlink -f "$so")")"; } 2>/dev/null |
        head -1 | cut -d: -f1)
    install -Dm644 "/usr/share/doc/$pkg/copyright" "$app/usr/share/doc/$pkg/copyright"
done
for pkg in "$py" python3-gi python3-cairo python3-pyudev pulseaudio-utils; do
    install -Dm644 "/usr/share/doc/$pkg/copyright" "$app/usr/share/doc/$pkg/copyright"
done

fetch https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage \
    $APPIMAGETOOL_SHA "$tools/appimagetool"
fetch https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64 $RUNTIME_SHA "$tools/runtime"
chmod +x "$tools/appimagetool"
ARCH=x86_64 "$tools/appimagetool" --appimage-extract-and-run --no-appstream --runtime-file "$tools/runtime" \
    "$app" "dist/hyperx-status-$VERSION-x86_64.AppImage"
