"""Print a Claude Desktop configuration fragment using this checkout's absolute paths."""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def config(data_dir: Path, allowed_roots: list[Path], bundled_openmp: bool) -> dict:
    import os

    environment = {"TS_MCP_DATA_DIR": str(data_dir.resolve())}
    if allowed_roots:
        environment["TS_MCP_ALLOWED_ROOTS"] = os.pathsep.join(str(path.resolve()) for path in allowed_roots)
    if bundled_openmp:
        sklearn = importlib.util.find_spec("sklearn")
        if sys.platform != "darwin" or not sklearn or not sklearn.origin:
            raise ValueError("--bundled-openmp requires the macOS scikit-learn wheel.")
        directory = Path(sklearn.origin).parent / ".dylibs"
        if not (directory / "libomp.dylib").is_file():
            raise ValueError("This scikit-learn installation does not have a bundled libomp.dylib.")
        environment["DYLD_LIBRARY_PATH"] = str(directory)
    return {"mcpServers": {"time-series-toolbox": {
        "command": str(Path(sys.executable).absolute()),
        "args": [str(ROOT / "scripts/serve.py")],
        "env": environment,
    }}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--allowed-root", type=Path, action="append", default=[])
    parser.add_argument("--bundled-openmp", action="store_true", help="Use the macOS OpenMP library from the locked sklearn wheel.")
    args = parser.parse_args()
    print(json.dumps(config(args.data_dir, args.allowed_root, args.bundled_openmp), indent=2))
