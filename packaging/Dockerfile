FROM ubuntu:24.04 AS sooperlooper-build
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    build-essential autoconf automake libtool libtool-bin gettext autopoint pkg-config curl ca-certificates \
    libjack-jackd2-dev libasound2-dev libsigc++-2.0-dev libsndfile1-dev libsamplerate0-dev \
    liblo-dev librubberband-dev libfftw3-dev libxml2-dev libncurses-dev
WORKDIR /src
# This revision corrects late REC commands at the preceding MIDI sync boundary.
RUN curl -fsSL --retry 3 https://codeload.github.com/abarker/sooperlooper-mods/tar.gz/5d4f322bb9e8817d81886ae466ac37646540cdee -o sooperlooper-source.tar.gz \
    && echo 'ce6fa1150218351c0fae5934507f2672ca4d2d86118f41ee8ab5d03fbf1c5fd3  sooperlooper-source.tar.gz' | sha256sum -c \
    && tar -xzf sooperlooper-source.tar.gz --strip-components=1 \
    && bash ./autogen.sh && ./configure --without-gui && make -j4

FROM ubuntu:24.04
USER root
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y --no-install-recommends python3 python3-gi python3-gi-cairo python3-dbus python3-numpy gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav jackd2 liblo7 libsigc++-2.0-0v5 libsndfile1 libsamplerate0 librubberband2 libfftw3-double3 libxml2 zita-ajbridge xserver-xephyr openbox x11-xserver-utils x11-utils wmctrl libnotify-bin xdg-user-dirs gcc libc6-dev libasound2-dev libjack-jackd2-dev libgtk-3-0t64 libxtst6 libxinerama1 libxcursor1 libxrandr2 libxrender1 libglib2.0-bin librsvg2-common ffmpeg a2jmidid alsa-utils dbus-x11 procps util-linux libgl1-mesa-dri libegl1 libegl-mesa0 libasound2-plugins fonts-dejavu-core fonts-liberation xauth xvfb ca-certificates file \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update -qq && apt-get install -y --no-install-recommends guitarix carla gstreamer1.0-pulseaudio gstreamer1.0-pipewire gstreamer1.0-alsa && rm -rf /var/lib/apt/lists/*
COPY audio-plugin-libraries.txt /tmp/fx-kit-audio-plugin-libraries.txt
RUN apt-get update -qq && sed '/^#/d; /^$/d' /tmp/fx-kit-audio-plugin-libraries.txt | xargs apt-get install -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
COPY --from=sooperlooper-build /src/src/sooperlooper /usr/local/bin/sooperlooper
COPY --from=sooperlooper-build /src/sooperlooper-source.tar.gz /src/COPYING /usr/share/doc/sooperlooper/
COPY native /opt/fx-kit/native
COPY legacy /opt/fx-kit/legacy
COPY apps /opt/fx-kit/apps
COPY runtime /opt/fx-kit/runtime
RUN cc -std=c11 -O2 -Wall -Wextra /opt/fx-kit/runtime/jack_isolated_bridge.c -ljack -lm -o /opt/fx-kit/runtime/jack-isolated-bridge
RUN cc -shared -fPIC -std=c11 -O2 -Wall -Wextra /opt/fx-kit/runtime/output_gain.c -ljack -lm -o /opt/fx-kit/runtime/output_gain.so
RUN cc -shared -fPIC -std=c11 -O2 -Wall -Wextra /opt/fx-kit/runtime/jack_client_name.c -ldl -o /opt/fx-kit/runtime/jack-client-name.so
COPY apps.json /opt/fx-kit/apps.json
RUN --network=none chmod +x /opt/fx-kit/runtime/systemd-run /opt/fx-kit/runtime/systemctl /opt/fx-kit/runtime/ToneLib-Zoom && ln -s /opt/fx-kit/native/ToneLib-GFX /usr/local/bin/ToneLib-GFX && ln -s /opt/fx-kit/native/sonicmaster/sonicmaster /usr/local/bin/sonicmaster
ENV PATH=/opt/fx-kit/runtime:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin PYTHONPATH=/opt/fx-kit/runtime GDK_BACKEND=x11
RUN if getent passwd 1000 >/dev/null; then userdel -r ubuntu; fi && useradd --uid 1000 --create-home kit
WORKDIR /home/kit
USER 1000:1000
ENTRYPOINT ["/usr/bin/python3", "/opt/fx-kit/runtime/entry.py"]
