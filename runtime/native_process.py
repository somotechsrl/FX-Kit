"""Close an owned native app through its event loop before sending signals."""
import subprocess


def close_process(process,*,window=None,env=None,timeout=4):
    if process is None or process.poll() is not None:return
    if window and env:
        try:
            request=subprocess.run(['wmctrl','-ic',window],env=env,capture_output=True,timeout=1)
            if request.returncode==0:
                process.wait(timeout=timeout)
                return
        except (OSError,subprocess.TimeoutExpired):pass
    process.terminate()
    try:process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:process.kill();process.wait()
