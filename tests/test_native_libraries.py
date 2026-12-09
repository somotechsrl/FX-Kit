import unittest
from unittest.mock import patch
import native_libraries


class NativeLibrariesTests(unittest.TestCase):
    def test_linux_names_and_explicit_override(self):
        for library, name in (('jack', 'libjack.so.0'), ('gstreamer', 'libgstreamer-1.0.so.0')):
            with self.subTest(library=library), patch.object(native_libraries.sys, 'platform', 'linux'), patch.dict(native_libraries.os.environ, {}, clear=True), patch.object(native_libraries.ctypes, 'CDLL') as load:
                native_libraries.load(library)
                load.assert_called_once_with(name)
        with patch.object(native_libraries.sys, 'platform', 'linux'), patch.dict(native_libraries.os.environ, {'FX_KIT_JACK_LIBRARY': '/private/libjack.so'}), patch.object(native_libraries.ctypes, 'CDLL') as load:
            native_libraries.load('jack')
            load.assert_called_once_with('/private/libjack.so')

    def test_unsupported_platform_cannot_bypass_check_with_override(self):
        for platform in ('darwin', 'win32', 'cygwin', 'freebsd'):
            with self.subTest(platform=platform), patch.object(native_libraries.sys, 'platform', platform), patch.dict(native_libraries.os.environ, {'FX_KIT_JACK_LIBRARY': '/private/libjack.so'}), patch.object(native_libraries.ctypes, 'CDLL') as load:
                with self.assertRaisesRegex(OSError, 'FX-Kit richiede Linux'):
                    native_libraries.load('jack')
                load.assert_not_called()
