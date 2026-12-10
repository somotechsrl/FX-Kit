FROM debian:trixie-slim AS toolchain
ARG DEBIAN_FRONTEND=noninteractive
ARG TARGET_ARCH=arm64
ARG TARGET_TRIPLET=aarch64-linux-gnu
RUN dpkg --add-architecture "$TARGET_ARCH" && apt-get update -qq \
    && apt-get install -y --no-install-recommends \
      build-essential crossbuild-essential-${TARGET_ARCH} autoconf automake libtool libtool-bin \
      gettext autopoint pkg-config curl ca-certificates \
      libjack-jackd2-dev:${TARGET_ARCH} libasound2-dev:${TARGET_ARCH} libsigc++-2.0-dev:${TARGET_ARCH} \
      libsndfile1-dev:${TARGET_ARCH} libsamplerate0-dev:${TARGET_ARCH} liblo-dev:${TARGET_ARCH} \
      librubberband-dev:${TARGET_ARCH} libfftw3-dev:${TARGET_ARCH} libxml2-dev:${TARGET_ARCH} libncurses-dev:${TARGET_ARCH} \
    && rm -rf /var/lib/apt/lists/*

FROM toolchain AS looper
WORKDIR /src
RUN curl -fsSL --retry 3 https://codeload.github.com/abarker/sooperlooper-mods/tar.gz/5d4f322bb9e8817d81886ae466ac37646540cdee -o sooperlooper-source.tar.gz \
    && echo 'ce6fa1150218351c0fae5934507f2672ca4d2d86118f41ee8ab5d03fbf1c5fd3  sooperlooper-source.tar.gz' | sha256sum -c \
    && tar -xzf sooperlooper-source.tar.gz --strip-components=1 \
    && bash ./autogen.sh \
    && ac_cv_file__System_Library_Frameworks_CoreMIDI_framework=no \
      PKG_CONFIG_LIBDIR=/usr/lib/${TARGET_TRIPLET}/pkgconfig:/usr/share/pkgconfig \
      ./configure --build="$(gcc -dumpmachine)" --host=${TARGET_TRIPLET} --without-gui \
    && make -j4

FROM toolchain AS build
ARG PACKAGE_NAME=fx-kit-raspberry
COPY package /package
COPY --from=looper /src/src/sooperlooper /package/opt/fx-kit/bin/sooperlooper
COPY --from=looper /src/sooperlooper-source.tar.gz /src/COPYING /package/usr/share/doc/${PACKAGE_NAME}/
RUN set -eux; cd /package/opt/fx-kit/runtime; \
    ${TARGET_TRIPLET}-gcc -shared -fPIC -O2 output_gain.c -ljack -lm -o output_gain.so; \
    ${TARGET_TRIPLET}-gcc -shared -fPIC -O2 loopback-bind.c -ldl -o loopback-bind.so; \
    ${TARGET_TRIPLET}-gcc -O2 ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi.c -lasound \
      -o ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi; \
    touch -r ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi.c ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi; \
    mkdir /artifact; \
    dpkg-deb --root-owner-group --build /package /artifact
FROM scratch
COPY --from=build /artifact/ /
