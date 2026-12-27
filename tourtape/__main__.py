"""Starts Tourtape: python -m tourtape. Or resets sign-in: python -m tourtape reset-sign-in"""

import argparse
import os
import socket
from pathlib import Path

from tourtape import access
from tourtape.app import create_app
from tourtape.database import Database
from tourtape.runtime import Runtime
from tourtape.server import serve


def main() -> None:
    env = os.environ.get
    parser = argparse.ArgumentParser(prog="python -m tourtape")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["start", "reset-sign-in"],
        default="start",
        help="reset-sign-in lets you in again when you are locked out (default: start)",
    )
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
    parser.add_argument(
        "--hostnames",
        default=env("TOURTAPE_HOSTNAMES", ""),
        help="names of your own that lead to Tourtape, separated by commas. "
        "IP addresses, short names, .local, .lan and .ts.net always work",
    )
    options = parser.parse_args()
    data_dir = Path(options.data).resolve()
    if options.command == "reset-sign-in":
        reset_sign_in(data_dir)
        return

    names = [name.strip() for name in options.hostnames.split(",") if name.strip()]
    app = create_app(Runtime(data_dir=data_dir, host_names=names))
    family = socket.AF_INET6 if ":" in options.host else socket.AF_INET
    listener = socket.create_server((options.host, options.port), family=family)
    print(f"Tourtape is at http://{options.host}:{listener.getsockname()[1]}", flush=True)
    serve(app, listener)


def reset_sign_in(data_dir: Path) -> None:
    """Works while the app runs, because both use the same database."""
    file = data_dir / "tourtape.db"
    if not file.exists():
        raise SystemExit(f"There is no Tourtape data in {data_dir}. Give its folder with --data.")
    code = access.reset(Database(file, Runtime(data_dir).migrations_dir))
    if not code:
        raise SystemExit("Setup isn't finished, so there is nothing to reset. Open Tourtape.")
    print("Sign-in was reset, and every browser was signed out. Nothing else changed.")
    print(f"Open Tourtape and sign in with this code: {code}")


if __name__ == "__main__":
    main()
