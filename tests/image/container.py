"""A container of the image, made the way that Unraid makes it from the template."""

import shlex
import subprocess
import time
from pathlib import Path
from xml.etree import ElementTree

from tests.harness import ROOT
from tests.image.internet import Internet

TEMPLATE = ROOT / "unraid" / "tourtape.xml"


def docker(*arguments: str | Path) -> str:
    result = subprocess.run(["docker", *arguments], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, f"docker {arguments[0]}: {result.stderr}"
    return result.stdout.strip()


class Container:
    def __init__(
        self,
        image: str,
        data_dir: Path,
        clock,
        internet: Internet,
        options: tuple[str, ...] = (),
        *,
        hardened: bool = True,  # With the extra parameters of the template.
        owner: str = "99:100",  # Of the data folder.
    ):
        self.image = image
        self.data_dir = data_dir
        self.clock = clock
        self.url = ""
        template = ElementTree.parse(TEMPLATE).getroot()
        self._options = shlex.split(template.findtext("ExtraParams")) if hardened else []
        for config in template.iter("Config"):
            value, target = config.text or config.get("Default"), config.get("Target")
            match config.get("Type"):
                case "Path":
                    self._options += ["-v", f"{data_dir}:{target}:{config.get('Mode')}"]
                case "Port":
                    self.port = target
                    self._options += ["-p", f"127.0.0.1::{target}"]
                case "Variable":
                    self._options += ["-e", f"{target}={value or ''}"]
        self._options += [
            *("-e", f"HTTPS_PROXY={internet.proxy}"),
            *("-e", "SSL_CERT_FILE=/authority.pem"),
            *("-v", f"{internet.authority}:/authority.pem:ro"),
            # Around the proxy, the real services lead nowhere.
            *(f"--add-host={name}:127.0.0.1" for name in internet.sites),
            *options,
        ]
        if not data_dir.exists():
            data_dir.mkdir()
        # The user who runs the tests may not give files away, but root in a container may.
        self._as_root("chown", "-R", owner, "/data")
        self.id = docker("create", *self._options, image)

    def _as_root(self, command: str, *arguments: str, options: tuple[str, ...] = ()) -> str:
        options = ("--rm", "--user=0", "-v", f"{self.data_dir}:/data", *options)
        return docker("run", *options, "--entrypoint", command, self.image, *arguments)

    def start(self) -> None:
        docker("start", self.id)
        deadline = time.monotonic() + 30
        while (health := self.inspect("{{.State.Health.Status}}")) != "healthy":
            assert time.monotonic() < deadline, f"The container is {health}:\n{self.log}"
            assert self.inspect("{{.State.Running}}") == "true", self.log
            time.sleep(0.1)
        self.url = "http://" + docker("port", self.id, self.port)

    def stop(self) -> None:
        docker("stop", self.id)

    def replace_data(self, database: Path) -> None:
        """Goes on with this database, as after copying one back."""
        self.stop()
        self._as_root("sh", "-c", "rm -rf /data/*")
        source = f"{database}:/early.db:ro"
        install = "install -o 99 -g 100 -m 600 /early.db /data/tourtape.db"
        self._as_root("sh", "-c", install, options=("-v", source))
        self.start()

    def restart(self) -> None:
        self.stop()
        self.start()

    def remove(self) -> None:
        docker("rm", "--force", "--volumes", self.id)

    def run(self, *command: str) -> str:
        """As in the container's console on Unraid."""
        return docker("exec", self.id, *command)

    def inspect(self, form: str) -> str:
        return docker("inspect", "-f", form, self.id)

    @property
    def log(self) -> str:
        result = subprocess.run(["docker", "logs", self.id], capture_output=True, text=True)
        return result.stdout + result.stderr

    def files(self) -> list[str]:
        """What is in the data folder, with the owner of each."""
        return self._as_root("find", "/data", "-printf", "%P %U:%G\n").splitlines()
