"""Resolve native dependencies without changing shared audio behavior."""
import ctypes
import os
import sys


def load(name):
    libraries = {
        'jack': {'linux': 'libjack.so.0', 'darwin': 'libjack.dylib',
                 'win32': 'libjack64.dll', 'cygwin': 'libjack64.dll'},
        'gstreamer': {'linux': 'libgstreamer-1.0.so.0', 'darwin': 'libgstreamer-1.0.0.dylib',
                      'win32': 'libgstreamer-1.0-0.dll', 'cygwin': 'cyggstreamer-1.0-0.dll'},
    }
    platform = 'cygwin' if sys.platform.startswith('cygwin') else sys.platform
    path = os.environ.get('FX_KIT_' + name.upper() + '_LIBRARY') or libraries[name].get(platform)
    if path is None:
        raise OSError('Piattaforma non supportata per ' + name + ': ' + platform)
    return ctypes.CDLL(path)


def native_jack_notifications():return sys.platform in ('win32','cygwin')
