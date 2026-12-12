"""Expose the toolbox's stdio MCP sessions through a container-local socket."""

import argparse
import os
import socket
import socketserver
import sys
import threading
from contextlib import suppress
from pathlib import Path

SOCKET_PATH = Path("/tmp/time-series-toolbox/mcp.sock")


class ToolboxConnection(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        # The listener forks one child per client. The child replaces itself
        # with the normal MCP entry point, so SDK framing and negotiation stay intact.
        descriptor = self.request.fileno()
        os.dup2(descriptor, sys.stdin.fileno())
        os.dup2(descriptor, sys.stdout.fileno())
        os.execv(sys.executable, [sys.executable, "-m", "server.main"])


def serve(path: Path = SOCKET_PATH) -> None:
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if path.is_socket():
        path.unlink()
    with socketserver.ForkingUnixStreamServer(str(path), ToolboxConnection) as server:
        server.serve_forever()


def connect(path: Path = SOCKET_PATH) -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.connect(str(path))

        def forward_input() -> None:
            with suppress(BrokenPipeError, ConnectionResetError):
                while chunk := os.read(sys.stdin.fileno(), 65536):
                    stream.sendall(chunk)
            with suppress(OSError):
                stream.shutdown(socket.SHUT_WR)

        threading.Thread(target=forward_input, daemon=True).start()
        with suppress(BrokenPipeError, ConnectionResetError):
            while chunk := stream.recv(65536):
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["serve", "connect"])
    args = parser.parse_args()
    if args.mode == "serve":
        serve()
    else:
        connect()
