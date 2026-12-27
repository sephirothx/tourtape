"""Starts Tourtape: python -m tourtape"""

import argparse
import os
import socket
from pathlib import Path

from tourtape.app import create_app
from tourtape.runtime import Runtime
from tourtape.server import serve


def main() -> None:
    env = os.environ.get
    parser = argparse.ArgumentParser(prog="python -m tourtape")
    parser.add_argument(
        "--data", default=env("TOURTAPE_DATA", "data"), help="folder for all data (default: data)"
    )
    parser.add_argument(
        "--host",
        default=env("TOURTAPE_HOST", "127.0.0.1"),
        help="address to listen on (default: 127.0.0.1, this computer only)",
    )
    parser.add_argument(
        "--port", type=int, default=env("TOURTAPE_PORT", "8788"), help="port (default: 8788)"
    )
    options = parser.parse_args()

    app = create_app(Runtime(data_dir=Path(options.data).resolve()))
    family = socket.AF_INET6 if ":" in options.host else socket.AF_INET
    listener = socket.create_server((options.host, options.port), family=family)
    print(f"Tourtape is at http://{options.host}:{listener.getsockname()[1]}", flush=True)
    serve(app, listener)


if __name__ == "__main__":
    main()
