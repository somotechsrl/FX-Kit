FROM debian:trixie-slim AS toolchain
ARG DEBIAN_FRONTEND=noninteractive
RUN dpkg --add-architecture arm64 && apt-get update -qq \
    && apt-get install -y --no-install-recommends \
      build-essential crossbuild-essential-arm64 autoconf automake libtool libtool-bin \
      gettext autopoint pkg-config curl ca-certificates \
      libjack-jackd2-dev:arm64 libasound2-dev:arm64 libsigc++-2.0-dev:arm64 \
      libsndfile1-dev:arm64 libsamplerate0-dev:arm64 liblo-dev:arm64 \
      librubberband-dev:arm64 libfftw3-dev:arm64 libxml2-dev:arm64 libncurses-dev:arm64 \
    && rm -rf /var/lib/apt/lists/*

FROM toolchain AS looper
WORKDIR /src
RUN curl -fsSL --retry 3 https://codeload.github.com/abarker/sooperlooper-mods/tar.gz/5d4f322bb9e8817d81886ae466ac37646540cdee -o sooperlooper-source.tar.gz \
    && echo 'ce6fa1150218351c0fae5934507f2672ca4d2d86118f41ee8ab5d03fbf1c5fd3  sooperlooper-source.tar.gz' | sha256sum -c \
    && tar -xzf sooperlooper-source.tar.gz --strip-components=1 \
    && bash ./autogen.sh \
    && ac_cv_file__System_Library_Frameworks_CoreMIDI_framework=no \
      PKG_CONFIG_LIBDIR=/usr/lib/aarch64-linux-gnu/pkgconfig:/usr/share/pkgconfig \
      ./configure --build="$(gcc -dumpmachine)" --host=aarch64-linux-gnu --without-gui \
    && make -j4

FROM toolchain AS build
COPY package /package
COPY --from=looper /src/src/sooperlooper /package/opt/fx-kit/bin/sooperlooper
COPY --from=looper /src/sooperlooper-source.tar.gz /src/COPYING /package/usr/share/doc/fx-kit-raspberry/
RUN set -eux; cd /package/opt/fx-kit/runtime; \
    aarch64-linux-gnu-gcc -shared -fPIC -O2 output_gain.c -ljack -lm -o output_gain.so; \
    aarch64-linux-gnu-gcc -shared -fPIC -O2 loopback-bind.c -ldl -o loopback-bind.so; \
    aarch64-linux-gnu-gcc -O2 ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi.c -lasound \
      -o ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi; \
    touch -r ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi.c ../apps/tlzoom-kit/config/Jack/Drivers.d/tsmega-midi; \
    mkdir /artifact; \
    dpkg-deb --root-owner-group --build /package /artifact
FROM scratch
COPY --from=build /artifact/ /
