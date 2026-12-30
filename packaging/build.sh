#!/bin/bash
# Build packages into dist/. Usage: packaging/build.sh rpm|deb|appimage...
# rpm and deb need curl; appimage must run as root in a debian:12 container.
set -euo pipefail
cd "$(dirname "$0")/.."

NFPM=2.49.2
NFPM_SHA=494554fc9105c0bcea5c5e8e6cb9b4ac155ff5b22f27501c9e9e8d8803ca1c15

# Without VERSION: a snapshot that sorts before any release
export VERSION="${VERSION:-0.0.0~git$(date -u +%Y%m%d%H%M)}"
mkdir -p dist
tools=$(mktemp -d)
trap 'rm -rf "${tools:?}"' EXIT

fetch() { # url sha256 file
    curl -fsSL --retry 3 -o "$3" "$1"
    echo "$2  $3" | sha256sum -c --quiet
}

for format in "$@"; do
    case $format in
    rpm | deb)
        if [ ! -x "$tools/nfpm" ]; then
            fetch "https://github.com/goreleaser/nfpm/releases/download/v$NFPM/nfpm_${NFPM}_Linux_x86_64.tar.gz" \
                "$NFPM_SHA" "$tools/nfpm.tar.gz"
            tar -xzf "$tools/nfpm.tar.gz" -C "$tools" nfpm
        fi
        "$tools/nfpm" package -f packaging/nfpm.yaml -p "$format" -t dist/
        ;;
    appimage)
        # shellcheck source=packaging/appimage.sh
        . packaging/appimage.sh
        ;;
    *)
        echo "unknown format: $format" >&2
        exit 2
        ;;
    esac
done
ls -l dist
