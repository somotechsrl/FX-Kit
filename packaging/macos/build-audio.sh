#!/bin/bash
# Builds JACK, SooperLooper, Carla and their libraries from source on an Intel Mac with
# the Command Line Tools: no Homebrew, so the result also runs on macOS 11.
# Usage: build-audio.sh <checked sources> <work and output folder>
set -euo pipefail
project=$(cd "$(dirname "$0")/../.." && pwd)
sources=$(cd "$1" && pwd)
mkdir -p "$2"
work=$(cd "$2" && pwd)
(cd "$sources" && shasum -a 256 --check --quiet "$project/packaging/macos/SOURCES.sha256")
export MACOSX_DEPLOYMENT_TARGET=11.0
export PREFIX="$work/local" TOOLS="$work/tools"
export PATH="$TOOLS/bin:$work/cmake/CMake.app/Contents/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig" ACLOCAL_PATH="$TOOLS/share/aclocal"
export CFLAGS="-O2 -arch x86_64 -I$PREFIX/include" LDFLAGS="-L$PREFIX/lib -Wl,-headerpad_max_install_names"
export CXXFLAGS="$CFLAGS"
jobs=$(sysctl -n hw.ncpu)
mkdir -p "$PREFIX/lib/pkgconfig" "$TOOLS" "$work/done"

# build <name> <command…>: unpacks <name>.tar.* and runs the command there, once.
build() {
    local name=$1; shift
    [ -e "$work/done/$name" ] && return
    echo "== $name"
    rm -rf "${work:?}/$name"; mkdir "$work/$name"
    tar -xf "$sources/$name".tar.* --strip-components=1 -C "$work/$name"
    # Not in an "||" list: there the shell would go on after a failed command.
    set +e
    (set -e; cd "$work/$name"; "$@") > "$work/$name.log" 2>&1
    local status=$?
    set -e
    [ $status = 0 ] || { echo "== $name: errore"; tail -40 "$work/$name.log"; exit 1; }
    touch "$work/done/$name"
}
make_install() { make -j"$jobs" && make install; }
tool() { ./configure --prefix="$TOOLS" --disable-dependency-tracking && make_install; }
autotools() { ./configure --prefix="$PREFIX" --disable-static "$@" && make_install; }
with_cmake() {
    cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DCMAKE_PREFIX_PATH="$PREFIX" -DCMAKE_INSTALL_NAME_DIR="$PREFIX/lib" \
        -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DBUILD_SHARED_LIBS=ON -DBUILD_TESTING=OFF "$@"
    cmake --build build -j"$jobs"
    cmake --install build
}
pkgconf_tool() { tool; ln -sf pkgconf "$TOOLS/bin/pkg-config"; }
rubberband_single() {
    clang++ $CXXFLAGS -std=c++11 -DNDEBUG -DHAVE_VDSP -DUSE_BQRESAMPLER -dynamiclib \
        -install_name "$PREFIX/lib/librubberband.2.dylib" $LDFLAGS \
        -o "$PREFIX/lib/librubberband.2.dylib" single/RubberBandSingle.cpp -framework Accelerate
    ln -sf librubberband.2.dylib "$PREFIX/lib/librubberband.dylib"
    mkdir -p "$PREFIX/include/rubberband"; cp rubberband/*.h "$PREFIX/include/rubberband/"
    printf 'Name: rubberband\nDescription: Rubber Band\nVersion: 3.3.0\nLibs: -L%s/lib -lrubberband\nCflags: -I%s/include\n' \
        "$PREFIX" "$PREFIX" > "$PREFIX/lib/pkgconfig/rubberband.pc"
}
jack_server() {
    patch -p1 < "$project/packaging/macos/jack-client-close.patch"
    python3 ./waf configure --prefix="$PREFIX" --celt=no --opus=no --samplerate=no \
        --portaudio=no --db=no --doxygen=no
    python3 ./waf build -j"$jobs"
    python3 ./waf install
}
mp3() {
    # A symbol listed for export that LAME 3.100 no longer defines.
    sed -i '' '/lame_init_old/d' include/libmp3lame.sym
    autotools --disable-frontend
}
osc() {
    patch -p1 < "$project/packaging/windows/liblo-loopback.patch"
    autotools --disable-examples --disable-tests --disable-tools
}
looper() {
    patch -p1 < "$project/packaging/sooperlooper-sync-bounds.patch"
    patch -p1 < "$project/packaging/sooperlooper-resume-fade.patch"
    sed -i '' 's/libtool gettext autopoint$/libtool/' autogen.sh
    bash ./autogen.sh
    XML_CFLAGS="-I$(xcrun --show-sdk-path)/usr/include/libxml2" XML_LIBS=-lxml2 \
        CXXFLAGS="$CXXFLAGS -std=c++14" ./configure --without-gui
    make -j"$jobs"
    cp src/sooperlooper "$PREFIX/bin/"
}
# Only the host library: the editor and the discovery tool belong to the Carla
# application, OSC to its remote control.
carla_host() {
    patch -p1 < "$project/packaging/carla-lv2-dry-wet.patch"
    make -j"$jobs" HAVE_LIBLO=false backend
    install -m 755 bin/libcarla_standalone2.dylib "$PREFIX/lib/"
    install_name_tool -id "$PREFIX/lib/libcarla_standalone2.dylib" "$PREFIX/lib/libcarla_standalone2.dylib"
}
build cmake true
build pkgconf pkgconf_tool
# Independent libraries are built side by side; each group runs in order.
autotools_chain() { build m4 tool; build autoconf tool; build automake tool; build libtool tool; }
codecs() {
    build libogg with_cmake
    build libvorbis with_cmake
    build flac with_cmake -DBUILD_PROGRAMS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_DOCS=OFF -DINSTALL_MANPAGES=OFF -DBUILD_CXXLIBS=OFF
    build opus with_cmake
    build lame mp3
    build mpg123 autotools --disable-components --enable-libmpg123
    build libsndfile with_cmake -DPYTHON_EXECUTABLE=/usr/bin/python3 -DBUILD_PROGRAMS=OFF -DBUILD_EXAMPLES=OFF
}
dsp() {
    build libsamplerate with_cmake -DLIBSAMPLERATE_EXAMPLES=OFF
    build rubberband rubberband_single
    build fftw autotools --enable-shared --disable-fortran
}
control() { build liblo osc; build libsigc autotools --disable-documentation; build aften with_cmake -DSHARED=ON; build jack2 jack_server; }
jobs=$(((jobs + 1) / 2))
running=()
for group in autotools_chain codecs dsp control; do $group & running+=($!); done
for pid in "${running[@]}"; do wait "$pid"; done
running=()
build sooperlooper looper & running+=($!)
build carla carla_host & running+=($!)
for pid in "${running[@]}"; do wait "$pid"; done
echo COMPLETATO
