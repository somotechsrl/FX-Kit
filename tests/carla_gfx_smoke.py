#!/usr/bin/env python3
"""Verify ToneLib GFX audio ports, editor and NAM project restore in private JACK."""
import ctypes
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time


def request(control, command):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(8)
        connection.connect(str(control))
        connection.sendall(json.dumps(command).encode() + b"\n")
        with connection.makefile() as response:
            reply = json.load(response)
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["state"]


def wait_for(predicate, process, log):
    for _ in range(120):
        if process.poll() is not None:
            break
        if predicate():
            return
        time.sleep(0.1)
    raise RuntimeError(log.read_text(errors="replace"))


def insert_factory_nam():
    x11 = ctypes.CDLL('libX11.so.6')
    xtst = ctypes.CDLL('libXtst.so.6')
    x11.XOpenDisplay.restype = ctypes.c_void_p
    display = ctypes.c_void_p(x11.XOpenDisplay(None))
    assert display.value, 'Xvfb display unavailable'

    def move(x, y):
        xtst.XTestFakeMotionEvent(display, 0, x, y, 0)
        x11.XFlush(display)
        time.sleep(.25)

    def button(pressed):
        xtst.XTestFakeButtonEvent(display, 1, int(pressed), 0)
        x11.XFlush(display)
        time.sleep(.25)

    try:
        # Default ToneLib window centred on the 1280x1024 Xvfb desktop.
        move(1031, 261)  # NAM tab
        button(True)
        button(False)
        move(945, 583)  # Factory Fender '65 Twin model
        button(True)
        for x, y in ((920, 581), (870, 554), (811, 514), (731, 460), (620, 416), (522, 414)):
            move(x, y)
        button(False)  # Drop on the empty chain
    finally:
        x11.XCloseDisplay(display)


with tempfile.TemporaryDirectory(prefix="carla-gfx-") as directory:
    home = Path(directory)
    env = dict(os.environ, HOME=directory, XDG_CONFIG_HOME=str(home / "config"))
    jack_log = home / "jack.log"
    host_log = home / "carla.log"
    control = home / "control.sock"
    client = "FXKit_Carla_GFX"
    plugin = "/usr/lib/vst3/ToneLib-GFX.vst3"
    with jack_log.open("wb") as audio_log, host_log.open("wb") as application_log:
        jack = subprocess.Popen(
            ["jackd", "--no-realtime", "-d", "dummy", "-r", "48000", "-p", "256"],
            env=env, stdout=audio_log, stderr=subprocess.STDOUT,
        )
        try:
            wait_for(lambda: subprocess.run(
                ["jack_lsp"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ).returncode == 0, jack, jack_log)
            host = subprocess.Popen(
                [os.environ["FX_KIT_QA_RUST_BINARY"], "--carla-host", "--root", directory,
                 "--carla-socket", str(control), "--carla-name", client, "--carla-vst3", plugin],
                env=env, stdout=application_log, stderr=subprocess.STDOUT,
            )
            try:
                wait_for(control.exists, host, host_log)
                state = request(control, None)
                assert state["effect_count"] == 1 and "tonelib" in state["effect_name"].lower(), state
                ports = subprocess.check_output(["jack_lsp"], env=env, text=True)
                assert all(f"{client}:{port}" in ports for port in
                           ("audio-in1", "audio-in2", "audio-out1", "audio-out2")), ports
                try:
                    request(control, {"op": "native-editor"})
                except (OSError, ValueError) as error:
                    raise RuntimeError(host_log.read_text(errors="replace")) from error
                def plugin_window():
                    windows = subprocess.check_output(["xwininfo", "-root", "-tree"], env=env, text=True)
                    return "tonelib" in windows.lower()

                try:
                    wait_for(plugin_window, host, host_log)
                except RuntimeError as error:
                    raise RuntimeError(subprocess.check_output(
                        ["xwininfo", "-root", "-tree"], env=env, text=True,
                    )) from error

                time.sleep(.5)
                insert_factory_nam()
                prepared = 'NAM model prepared, model sample rate:'
                wait_for(lambda: prepared in host_log.read_text(errors='replace'), host, host_log)
                assert "Rig - Fender '65 Twin.nam" in host_log.read_text(errors='replace')
                project = home / 'nam-test.carxp'
                request(control, {'op': 'save-project', 'path': str(project)})
                request(control, {'op': 'load-project', 'path': str(project)})
                wait_for(lambda: host_log.read_text(errors='replace').count(prepared) >= 2, host, host_log)
                assert request(control, None)['effect_count'] == 1
            finally:
                host.terminate()
                host.wait(timeout=8)
        finally:
            jack.terminate()
            jack.wait(timeout=8)

print("ToneLib GFX VST3: stereo JACK ports, editor, Fender NAM load and project restore verified")
