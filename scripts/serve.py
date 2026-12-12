"""Absolute-path entry point for desktop hosts that start in a different directory."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.main import create_server  # noqa: E402

if __name__ == "__main__":
    create_server().run("stdio")
