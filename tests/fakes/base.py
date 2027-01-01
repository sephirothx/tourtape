"""A local HTTP server that stands in for an outside service."""

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]  # Names in lower case.
    body: str
    raw_query: str = ""  # As it was sent, before decoding.


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    content_type: str = "application/json"
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def json(cls, data, status: int = 200) -> Response:
        return cls(status, json.dumps(data).encode())


# The request was carried out, but the connection broke before the answer.
NO_ANSWER = Response(0)


class FakeService:
    """Subclasses answer requests in `handle`. Tests change `outage` to break the service."""

    host = "127.0.0.1"  # Where all fakes listen. A container needs another address.

    def __init__(self):
        self.outage: str | None = None  # None, "down" or "hanging"
        self.drips: str | None = None  # "headers" or "body", to send that byte by byte.
        self.requests: list[Request] = []
        self.gate = threading.Event()  # Cleared by a test to hold every answer back.
        self.gate.set()
        self._released = threading.Event()
        self._server = ThreadingHTTPServer((self.host, 0), self._handler())
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self.url = f"http://{self.host}:{self.port}"
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def handle(self, request: Request) -> Response:
        raise NotImplementedError

    def close(self) -> None:
        self._released.set()
        self.gate.set()
        self._server.shutdown()
        self._server.server_close()

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True  # Else each answer takes 40 ms on Linux.

            def answer(self):
                url = urlsplit(self.path)
                request = Request(
                    self.command,
                    url.path,
                    {name: values[-1] for name, values in parse_qs(url.query).items()},
                    {name.lower(): value for name, value in self.headers.items()},
                    self.rfile.read(int(self.headers.get("Content-Length", 0))).decode(),
                    url.query,
                )
                fake.requests.append(request)
                fake.gate.wait(20)
                if fake.outage == "hanging":
                    fake._released.wait(30)
                if fake.outage:
                    self.close_connection = True
                    return
                response = fake.handle(request)
                if response is NO_ANSWER:
                    self.close_connection = True
                    return
                if fake.drips:
                    self.drip(response)
                    return
                self.send_response(response.status)
                self.send_header("Content-Type", response.content_type)
                self.send_header("Content-Length", str(len(response.body)))
                for name, value in response.headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(response.body)

            def drip(self, response):
                self.close_connection = True
                status = f"HTTP/1.1 {response.status} Some words\r\n".encode()
                head = status + f"Content-Length: {len(response.body)}\r\n\r\n".encode()
                if fake.drips == "body":
                    self.wfile.write(head)
                try:
                    for byte in response.body if fake.drips == "body" else head + response.body:
                        self.wfile.write(bytes([byte]))
                        time.sleep(0.1)
                except OSError:
                    pass  # Tourtape gave up.

            do_GET = do_POST = do_PUT = do_DELETE = answer

            def log_message(self, *args):
                pass

        return Handler
