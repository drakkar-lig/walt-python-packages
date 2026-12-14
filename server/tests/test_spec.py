"""Unit tests of the activation of image features (/etc/walt/image.spec)."""
import sys

import pytest
from plumbum import local
from walt.server import spec


@pytest.fixture
def fake_chroot(tmp_path, monkeypatch):
    # run the command on the host, ignoring the chroot directory
    script = tmp_path / "fake-chroot"
    script.write_text('#!/bin/sh\nshift\nexec "$@"\n')
    script.chmod(0o755)
    monkeypatch.setattr(spec, "chroot", local[str(script)])
    monkeypatch.setattr(spec, "get_server_features",
                        lambda: {"feat-a", "feat-b"})


def write_script(tmp_path, name, content):
    script = tmp_path / name
    script.write_text("#!/bin/sh\n" + content)
    script.chmod(0o755)
    return str(script)


class Printer:
    def __init__(self):
        self.stdout, self.stderr = [], []

    def __call__(self, msg, file=sys.stdout):
        lines = self.stderr if file is sys.stderr else self.stdout
        lines.extend(line for line in msg.splitlines() if line.strip())


def test_chroot_path_includes_bin(tmp_path, fake_chroot):
    cmd = write_script(tmp_path, "activate.sh", 'echo "PATH=$PATH"\n')
    printer = Printer()
    # systemd's default PATH on a distribution with a merged /usr
    # (plumbum commands use local.env, not os.environ)
    with local.env(PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin"):
        spec.enable_matching_features(
            "/unused", {"features": {"feat-a": cmd}}, printer)
    path = [line for line in printer.stdout if line.startswith("PATH=")]
    assert len(path) == 1
    dirs = path[0][len("PATH="):].split(":")
    assert "/bin" in dirs and "/sbin" in dirs
    assert printer.stderr == []


def test_failure_is_reported(tmp_path, fake_chroot):
    cmd = write_script(tmp_path, "activate.sh",
                       "echo 'ln: not found' >&2\nexit 127\n")
    printer = Printer()
    spec.enable_matching_features(
        "/unused", {"features": {"feat-a": cmd}}, printer)
    assert len(printer.stderr) == 2
    assert "exit status 127" in printer.stderr[0]
    assert "'feat-a' is not enabled" in printer.stderr[0]
    assert printer.stderr[1] == "ln: not found"


def test_only_matching_features(tmp_path, fake_chroot):
    cmd = write_script(tmp_path, "activate.sh", "echo ran\n")
    printer = Printer()
    spec.enable_matching_features(
        "/unused", {"features": {"feat-a": cmd, "feat-c": cmd}}, printer)
    assert printer.stdout.count("ran") == 1
    assert printer.stderr == []
