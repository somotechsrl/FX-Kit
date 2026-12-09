"""Resolve shared native Linux dependencies, including explicit library overrides."""
import ctypes
import os
import sys


LIBRARIES = {
    'jack': 'libjack.so.0',
    'gstreamer': 'libgstreamer-1.0.so.0',
}


def load(name):
    if sys.platform != 'linux':
        raise OSError('FX-Kit richiede Linux: ' + sys.platform)
    path = os.environ.get('FX_KIT_' + name.upper() + '_LIBRARY') or LIBRARIES[name]
    return ctypes.CDLL(path)
