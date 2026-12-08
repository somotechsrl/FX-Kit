import unittest
from unittest.mock import patch
import native_libraries

class NativeLibrariesTests(unittest.TestCase):
 def test_platform_names_and_explicit_override(self):
  for platform,name in (('linux','libjack.so.0'),('darwin','libjack.dylib'),('win32','libjack64.dll'),('cygwin','libjack64.dll')):
   with self.subTest(platform=platform),patch.object(native_libraries.sys,'platform',platform),patch.dict(native_libraries.os.environ,{},clear=True),patch.object(native_libraries.ctypes,'CDLL') as load:
    native_libraries.load('jack');load.assert_called_once_with(name)
  with patch.dict(native_libraries.os.environ,{'FX_KIT_JACK_LIBRARY':'/private/libjack.dll'}),patch.object(native_libraries.ctypes,'CDLL') as load:
   native_libraries.load('jack');load.assert_called_once_with('/private/libjack.dll')
