"""Prefer the native application's own JACK cleanup over process termination."""
import subprocess,sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from native_process import close_process

class NativeProcessClose(unittest.TestCase):
 def test_window_close_completes_without_signals(self):
  process=Mock();process.poll.return_value=None
  with patch('native_process.subprocess.run',return_value=Mock(returncode=0)) as request:
   close_process(process,window='0x123',env={'DISPLAY':':99'})
  request.assert_called_once_with(['wmctrl','-ic','0x123'],env={'DISPLAY':':99'},capture_output=True,timeout=1)
  process.wait.assert_called_once_with(timeout=4)
  process.terminate.assert_not_called();process.kill.assert_not_called()
 def test_headless_process_receives_graceful_signal(self):
  process=Mock();process.poll.return_value=None
  close_process(process)
  process.terminate.assert_called_once();process.kill.assert_not_called()
 def test_unresponsive_window_uses_existing_signal_fallback(self):
  process=Mock();process.poll.return_value=None
  process.wait.side_effect=[subprocess.TimeoutExpired('editor',4),None]
  with patch('native_process.subprocess.run',return_value=Mock(returncode=0)):
   close_process(process,window='0x123',env={'DISPLAY':':99'})
  process.terminate.assert_called_once();process.kill.assert_not_called()
 def test_exited_process_is_untouched(self):
  process=Mock();process.poll.return_value=0
  close_process(process)
  process.wait.assert_not_called();process.terminate.assert_not_called()
if __name__=='__main__':unittest.main()
