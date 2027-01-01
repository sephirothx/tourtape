"""Runs the app on a listening socket."""

import socket

import uvicorn
from starlette.applications import Starlette


def serve(app: Starlette, listener: socket.socket) -> None:
    # Always one process: background work and its locks live in it.
    config = uvicorn.Config(app, log_config=None, server_header=False, timeout_graceful_shutdown=3)
    uvicorn.Server(config).run(sockets=[listener])
