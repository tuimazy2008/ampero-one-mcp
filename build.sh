#!/bin/sh
# Builds the ampero CLI (ampero-re/client/target/release/ampero).
# Needs Rust (cargo) and the ALSA development files:
#   Debian/Ubuntu: sudo apt install libasound2-dev pkg-config
#   Fedora:        sudo dnf install alsa-lib-devel pkgconf
# Without sudo, unpack libasound2-dev into .alsa-dev/root instead:
#   apt-get download libasound2-dev && dpkg-deb -x libasound2-dev_*.deb .alsa-dev/root
set -e
HERE="$(dirname "$(readlink -f "$0")")"
R="$HERE/.alsa-dev/root"
if ! pkg-config --exists alsa 2>/dev/null && [ -d "$R" ]; then
    export PKG_CONFIG_SYSROOT_DIR="$R"
    export PKG_CONFIG_PATH="$R/usr/lib/x86_64-linux-gnu/pkgconfig"
fi
[ -f "$HERE/ampero-re/client/Cargo.toml" ] || git -C "$HERE" submodule update --init
cd "$HERE/ampero-re/client"
cargo build --release --bin ampero
