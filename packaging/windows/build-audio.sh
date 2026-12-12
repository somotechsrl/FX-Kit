#!/usr/bin/env bash
# Run inside an x64 Cygwin build environment with the SooperLooper prerequisites installed.
set -euo pipefail
export PATH="/usr/local/bin:/usr/bin:/bin:$PATH"

project=$(cd "$(dirname "$0")/../.." && pwd)
downloads=$(cd "$1" && pwd)
jack_sdk=$(cd "$2" && pwd)
destination=$3
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cd "$downloads"
sha256sum --check <<'DIGESTS'
ce6fa1150218351c0fae5934507f2672ca4d2d86118f41ee8ab5d03fbf1c5fd3  sooperlooper-source.tar.gz
e67c0716de55239de922c3d6d1b6f72fa8ee169dc35e0037e998fb56e4626f9b  liblo.tar.gz
DIGESTS
mkdir -p "$work/liblo" "$work/sooperlooper"
tar -xf liblo.tar.gz --strip-components=1 -C "$work/liblo"
tar -xf sooperlooper-source.tar.gz --strip-components=1 -C "$work/sooperlooper"

cd "$work/liblo"
patch -p1 < "$project/packaging/windows/liblo-loopback.patch"
bash ./autogen.sh --no-configure
./configure --disable-shared --enable-static --disable-examples --prefix="$work/local"
make -j4
make install
mkdir -p "$work/local/bin"
(
    cd src
    cc -O2 -DHAVE_CONFIG_H -I. -I.. -shared -Wl,--export-all-symbols \
        -Wl,--out-implib,"$work/local/lib/liblo.dll.a" \
        -o "$work/local/bin/cyglo-7.dll" \
        address.c send.c message.c server.c method.c blob.c bundle.c timetag.c \
        pattern_match.c version.c server_thread.c
)

cd "$work/sooperlooper"
patch -p1 < "$project/packaging/sooperlooper-sync-bounds.patch"
patch -p1 < "$project/packaging/sooperlooper-resume-fade.patch"
# The headless build does not use gettext. Upstream only checks for the tools.
sed -i 's/libtool gettext autopoint$/libtool/' autogen.sh
bash ./autogen.sh
PKG_CONFIG_PATH="$work/local/lib/pkgconfig:/usr/local/lib/pkgconfig" \
    JACK_CFLAGS="-I$jack_sdk/include" JACK_LIBS="-L$jack_sdk/lib -ljack64" \
    CPPFLAGS="-D_GNU_SOURCE -DJACK_WEAK_EXPORT=" \
    ./configure --without-gui
make -j4

mkdir -p "$destination"
cp src/sooperlooper.exe "$destination/"
cp "$work/local/bin"/cyglo-*.dll "$destination/"
