"""Compatibility entry point for the shared Rust desktop renderer checks."""
from pathlib import Path
import runpy
runpy.run_path(str(Path(__file__).with_name("rust_native_smoke.py")),run_name="__main__")
