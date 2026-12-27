"""Stands in for the internet, so that a container runs exactly as it would for a user.

The image has no way to replace the address of an outside service. It asks for the real names,
over https and through the proxy that HTTPS_PROXY names, as any program does. This is that proxy.
It leads each name to its fake, with a certificate of an authority that only the test trusts.
"""

import socket
import ssl
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit

CONFIG = """
[req]
distinguished_name = name
[name]
[authority]
basicConstraints = critical, CA:TRUE
keyUsage = critical, keyCertSign
subjectKeyIdentifier = hash
[site]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
subjectAltName = {names}
"""


class Internet:
    def __init__(self, sites: dict[str, str], host: str, folder: Path):
        """`sites` has the address of the fake for each real name."""
        self.sites = sites
        self.refused: list[str] = []  # What was asked for, but has no fake.
        self.authority = folder / "authority.pem"
        self._tls = self._certificate(folder)
        self._listener = socket.create_server((host, 0))
        self.proxy = f"http://{host}:{self._listener.getsockname()[1]}"
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        self._listener.close()

    def _certificate(self, folder: Path) -> ssl.SSLContext:
        config = folder / "openssl.cnf"
        config.write_text(CONFIG.format(names=",".join(f"DNS:{name}" for name in self.sites)))

        def make(name: str, *options: str) -> None:
            command = f"openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN={name}"
            files = ["-keyout", folder / f"{name}.key", "-out", folder / f"{name}.pem"]
            subprocess.run(
                [*command.split(), "-config", config, "-extensions", name, *files, *options],
                check=True,
                capture_output=True,
            )

        make("authority")
        make("site", "-CA", self.authority, "-CAkey", folder / "authority.key")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(folder / "site.pem", folder / "site.key")
        return tls

    def _accept(self) -> None:
        while True:
            try:
                visitor, _ = self._listener.accept()
            except OSError:
                return  # Closed.
            threading.Thread(target=self._lead, args=(visitor,), daemon=True).start()

    def _lead(self, visitor: socket.socket) -> None:
        with visitor:
            head = b""
            while b"\r\n\r\n" not in head:
                if not (more := visitor.recv(4096)):
                    return
                head += more
            method, target, _ = head.decode().split(" ", 2)
            name = target.removesuffix(":443")
            if method != "CONNECT" or name not in self.sites:
                self.refused.append(f"{method} {target}")
                visitor.sendall(b"HTTP/1.1 502 Not faked\r\n\r\n")
                return
            visitor.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            site = urlsplit(self.sites[name])
            with (
                self._tls.wrap_socket(visitor, server_side=True) as inside,
                socket.create_connection((site.hostname, site.port)) as fake,
            ):
                back = threading.Thread(target=_pass_on, args=(fake, inside), daemon=True)
                back.start()
                _pass_on(inside, fake)
                back.join()


def _pass_on(source: socket.socket, target: socket.socket) -> None:
    try:
        while data := source.recv(65536):
            target.sendall(data)
        target.shutdown(socket.SHUT_WR)
    except OSError:
        pass  # One side hung up.
