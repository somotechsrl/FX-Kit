#!/usr/bin/env bash
# Builds the JACK client library of the Windows package, libjack64.dll, with
# jack-client-close.patch. The JACK server stays the official 1.9.22 build.
#   packaging/windows/build-jack-client.sh OUTPUT_DIR
# Runs itself in a Debian container; needs Docker and the network.
set -euo pipefail
image=debian:12
source=https://github.com/jackaudio/jack2/archive/refs/tags/v1.9.22.tar.gz
digest=1e42b9fc4ad7db7befd414d45ab2f8a159c0b30fcd6eee452be662298766a849
here=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" != --inside ]; then
    mkdir -p "$1"
    docker=(docker)
    docker info >/dev/null 2>&1 || docker=(sudo -n docker)
    exec "${docker[@]}" run --rm --network host -v "$here:/packaging:ro" -v "$(cd "$1" && pwd):/output" \
        "$image" bash /packaging/build-jack-client.sh --inside "$(id -u):$(id -g)"
fi
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -qqy --no-install-recommends ca-certificates curl make patch python3 \
    g++-mingw-w64-x86-64-win32 >/dev/null 2>&1
fetch() { # url digest file: the sources are also shipped with the package
    curl -fsSL "$1" -o "/output/$3"
    echo "$2  /output/$3" | sha256sum --check
}
fetch "$source" "$digest" jack2-1.9.22.tar.gz
# JACK needs POSIX regular expressions, which Windows lacks.
fetch http://deb.debian.org/debian/pool/main/t/tre/tre_0.8.0.orig.tar.gz \
    be8670a55198bc57485a6a8ae4b497d7db98ea25f90968585b7eb07d94c6a7dd tre-0.8.0.tar.gz
mkdir /tre /build
cd /tre
tar -xf /output/tre-0.8.0.tar.gz --strip-components=1
./configure -q --host=x86_64-w64-mingw32 --prefix=/deps --disable-shared --enable-static \
    --disable-agrep --disable-nls CFLAGS=-O2 >/dev/null
make -s -j4 >/dev/null 2>&1
make -s install >/dev/null 2>&1
# waf asks for the shared C++ runtime: only the static one is found first.
cp "$(x86_64-w64-mingw32-g++ -print-file-name=libstdc++.a)" /deps/lib/
cd /build
tar -xf /output/jack2-1.9.22.tar.gz --strip-components=1
patch -p1 < /packaging/jack-client-close.patch
export CC=x86_64-w64-mingw32-gcc CXX=x86_64-w64-mingw32-g++ AR=x86_64-w64-mingw32-ar
export CFLAGS=-O2 CXXFLAGS=-O2 CPPFLAGS=-I/deps/include LDFLAGS="-static -L/deps/lib"
python3 ./waf configure --platform=win32 >/dev/null
python3 ./waf build --targets=clientlib >/dev/null 2>&1
x86_64-w64-mingw32-strip -o /output/libjack64.dll build/common/libjack64.dll
cp /tre/LICENSE /output/TRE-LICENSE.txt
chown -R "$2" /output
