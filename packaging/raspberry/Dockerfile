FROM debian:trixie-slim AS toolchain
ARG DEBIAN_FRONTEND=noninteractive
ARG TARGET_ARCH=armhf
ARG TARGET_TRIPLET=arm-linux-gnueabihf
RUN dpkg --add-architecture "$TARGET_ARCH" && apt-get update -qq \
    && apt-get install -y --no-install-recommends \
      build-essential crossbuild-essential-${TARGET_ARCH} autoconf automake libtool libtool-bin \
      gettext autopoint pkg-config curl ca-certificates \
      libjack-jackd2-dev:${TARGET_ARCH} libasound2-dev:${TARGET_ARCH} libsigc++-2.0-dev:${TARGET_ARCH} \
      libsndfile1-dev:${TARGET_ARCH} libsamplerate0-dev:${TARGET_ARCH} liblo-dev:${TARGET_ARCH} \
      librubberband-dev:${TARGET_ARCH} libfftw3-dev:${TARGET_ARCH} libxml2-dev:${TARGET_ARCH} libncurses-dev:${TARGET_ARCH} \
      libmagic-dev:${TARGET_ARCH} xz-utils patch \
    && rm -rf /var/lib/apt/lists/*

FROM toolchain AS looper
WORKDIR /src
COPY sooperlooper-sync-bounds.patch sooperlooper-resume-fade.patch /src/
RUN curl -fsSL --retry 3 https://codeload.github.com/abarker/sooperlooper-mods/tar.gz/5d4f322bb9e8817d81886ae466ac37646540cdee -o sooperlooper-source.tar.gz \
    && echo 'ce6fa1150218351c0fae5934507f2672ca4d2d86118f41ee8ab5d03fbf1c5fd3  sooperlooper-source.tar.gz' | sha256sum -c \
    && tar -xzf sooperlooper-source.tar.gz --strip-components=1 \
    && patch -p1 < sooperlooper-sync-bounds.patch \
    && patch -p1 < sooperlooper-resume-fade.patch \
    && bash ./autogen.sh \
    && ac_cv_file__System_Library_Frameworks_CoreMIDI_framework=no \
      PKG_CONFIG_LIBDIR=/usr/lib/${TARGET_TRIPLET}/pkgconfig:/usr/share/pkgconfig \
      ./configure --build="$(gcc -dumpmachine)" --host=${TARGET_TRIPLET} --without-gui \
    && make -j4

# Debian 13 no longer ships Carla: build its headless standalone library from the
# same 2.5.8 sources and patches as amd64. Without Carla Control on the board, its
# OSC (liblo 0.32 clashes with Carla 2.5.8's lo_message typedef) is left out.
FROM toolchain AS carla
WORKDIR /src
COPY carla-lv2-dry-wet.patch /src/
RUN curl -fsSL --retry 3 https://codeload.github.com/falkTX/Carla/tar.gz/refs/tags/v2.5.8 -o carla.tar.gz \
    && curl -fsSL --retry 3 https://mirrors.edge.kernel.org/ubuntu/pool/universe/c/carla/carla_2.5.8-0ubuntu5.debian.tar.xz -o carla-debian.tar.xz \
    && echo '4ec96d06342ff28da4b80d4a76bc08fcaa5703726f96e5174afcdc4f7fc6195d  carla.tar.gz' | sha256sum -c \
    && echo '2f1276b65b8362ad74f3ef2900f3e078858dc2aa3b9d8025d694dae78ce44ddf  carla-debian.tar.xz' | sha256sum -c \
    && tar -xzf carla.tar.gz --strip-components=1 \
    && tar -xOf carla-debian.tar.xz debian/patches/0001_JackBridge1.patch | patch -p1 \
    && patch -p1 < carla-lv2-dry-wet.patch \
    && PKG_CONFIG=pkg-config PKG_CONFIG_LIBDIR=/usr/lib/${TARGET_TRIPLET}/pkgconfig:/usr/share/pkgconfig \
      make -j8 backend HAVE_LIBLO=false CC=${TARGET_TRIPLET}-gcc CXX=${TARGET_TRIPLET}-g++ AR=${TARGET_TRIPLET}-ar CXXFLAGS=-fpermissive \
    && ${TARGET_TRIPLET}-strip --strip-unneeded bin/libcarla_standalone2.so

FROM toolchain AS build
ARG PACKAGE_NAME=fx-kit-bundle
COPY package /package
COPY --from=looper /src/src/sooperlooper /package/opt/fx-kit/bin/sooperlooper
COPY --from=looper /src/sooperlooper-source.tar.gz /src/COPYING /src/sooperlooper-*.patch /package/usr/share/doc/${PACKAGE_NAME}/
COPY --from=carla /src/bin/libcarla_standalone2.so /package/opt/fx-kit/lib/carla/libcarla_standalone2.so
COPY --from=carla /src/carla.tar.gz /src/carla-debian.tar.xz /src/carla-lv2-dry-wet.patch /package/usr/share/doc/${PACKAGE_NAME}/carla/
RUN set -eux; cd /package/opt/fx-kit/runtime; \
    ${TARGET_TRIPLET}-gcc -shared -fPIC -O2 loopback-bind.c -ldl -o loopback-bind.so; \
    mkdir /artifact; \
    dpkg-deb --root-owner-group --build /package /artifact
FROM scratch
COPY --from=build /artifact/ /
