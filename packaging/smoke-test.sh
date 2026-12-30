#!/bin/bash
# Start the tray on a private session bus, ask it for its icon and menu, stop it.
# For machines without the dongle. Usage: packaging/smoke-test.sh COMMAND [ARG...]
set -euo pipefail
if [ -z "${SMOKE_INNER:-}" ]; then
    SMOKE_INNER=1 exec dbus-run-session -- "$0" "$@"
fi

"$@" &
pid=$!
trap 'kill $pid 2>/dev/null || :' EXIT
get() {
    gdbus call --session --dest io.github.hyperx_tray --object-path /StatusNotifierItem \
        --method org.freedesktop.DBus.Properties.Get org.kde.StatusNotifierItem "$1"
}
for _ in {1..50}; do
    get Status 2>/dev/null && break
    kill -0 $pid
    sleep .2
done
[ "$(get Status)" = "(<'Passive'>,)" ]
get IconPixmap | grep -q '(40, 40,'
gdbus introspect --session --dest io.github.hyperx_tray --object-path /MenuBar | grep -q com.canonical.dbusmenu
# Without FUSE an AppImage runs the tray as a child, so ask the bus which process it is
tray=$(gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
    --method org.freedesktop.DBus.GetConnectionUnixProcessID io.github.hyperx_tray | grep -oE '[0-9]+,' | tr -d ,)
kill -TERM "$tray"
wait $pid
trap - EXIT
echo "smoke test passed"
