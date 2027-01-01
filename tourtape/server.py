"""Runs the app on a listening socket."""

import socket

import uvicorn
from starlette.applications import Starlette


def serve(app: Starlette, listener: socket.socket) -> None:
    # Each connection inherits this. Without it, Linux holds the end of an answer back until the
    # browser confirms the start, which takes 40 ms.
    listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    # Always one process: background work and its locks live in it.
    config = uvicorn.Config(app, log_config=None, server_header=False, timeout_graceful_shutdown=3)
    uvicorn.Server(config).run(sockets=[listener])
