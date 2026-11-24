FROM glzoom-kit-wine:local
USER root
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y --no-install-recommends python3 python3-gi python3-gi-cairo python3-dbus python3-numpy gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav jackd2 sooperlooper guitarix zita-ajbridge xserver-xephyr openbox x11-xserver-utils x11-utils wmctrl libnotify-bin xdg-user-dirs gcc libasound2-dev libjack-jackd2-dev libgtk-3-0t64 libxtst6 libxinerama1 libxcursor1 libxrandr2 libxrender1 libglib2.0-bin librsvg2-common ffmpeg a2jmidid alsa-utils dbus-x11 procps util-linux libgl1-mesa-dri \
    && rm -f /usr/bin/slgui /usr/share/applications/sooperlooper.desktop /usr/share/pixmaps/sooperlooper.xpm \
    && rm -rf /var/lib/apt/lists/*
COPY legacy /opt/fx-kit/legacy
COPY apps /opt/fx-kit/apps
COPY guitar-lab /opt/fx-kit/guitar-lab
COPY runtime /opt/fx-kit/runtime
RUN --network=none cp /opt/fx-kit/runtime/libEGL.so.1 /opt/fx-kit/runtime/libEGL_mesa.so.0 /usr/local/lib/ && mkdir -p /usr/share/glvnd/egl_vendor.d && cp /opt/fx-kit/runtime/50_mesa.json /usr/share/glvnd/egl_vendor.d/ && ldconfig
COPY apps.json /opt/fx-kit/apps.json
RUN --network=none chmod +x /opt/fx-kit/runtime/systemd-run /opt/fx-kit/runtime/systemctl /opt/fx-kit/runtime/ToneLib-Zoom && ln -s /opt/fx-kit/runtime/ToneLib-Zoom /usr/local/bin/ToneLib-Zoom && ln -s /opt/fx-kit/apps/tonelib-kit/vendor/ToneLib-GFX /usr/local/bin/ToneLib-GFX
ENV PATH=/opt/fx-kit/runtime:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin PYTHONPATH=/opt/fx-kit/runtime WINEDEBUG=-all WINEDLLOVERRIDES=winemenubuilder.exe=d GDK_BACKEND=x11
USER 1000:1000
ENTRYPOINT ["/usr/bin/python3", "/opt/fx-kit/runtime/entry.py"]
