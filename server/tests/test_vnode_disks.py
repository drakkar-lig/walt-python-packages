"""Unit tests of walt-virtual-node: disk templates and start procedure."""
import pytest

from walt.virtual.node import node


@pytest.mark.parametrize("template", ["ext4", "hybrid-boot-v", "hybrid-boot-p"])
def test_obsolete_hybrid_templates_give_ext4_disks(monkeypatch, template):
    # WalT 11.0 still accepts the hybrid-boot-v/p templates of WalT 10.0
    # (with a warning); walt-virtual-node used to crash when formatting
    # such a disk (part_type undefined), and the server then crashed when
    # trying to hard-reboot this vnode.
    commands = []
    monkeypatch.setattr(node, "do", lambda cmd, **kwargs: commands.append(
            (cmd, kwargs.get("input"))))
    monkeypatch.setattr(node.subprocess, "run",
            lambda *args, **kwargs: type("Res", (), {"stdout": "/dev/loop7"}))
    node.apply_disk_template("/tmp/disk.dd", template)
    assert commands[0][1] == " 1 : start=2048 type=83"
    assert commands[2][0] == "mkfs.ext4 /dev/loop7"


class FakeApp:
    _disks = "8G[template=swap]"


def make_vm():
    vm = node.VirtualMachine(FakeApp())
    vm.calls = []
    vm._steps = ["load_env", "boot_delay", "start_qemu"]
    for step in vm._steps:
        setattr(vm, step, lambda step=step: vm.calls.append(step))
    return vm


@pytest.mark.parametrize("command", ["CONF", "KILL_VM"])
def test_command_during_start_restarts_it(command):
    # A config change sent right after the vnode process started (e.g.,
    # "walt node create" followed by "walt node config"), before qemu was
    # started, was ignored until the next reboot, and so was KILL_VM.
    vm = make_vm()
    vm.run_next_step()  # load_env
    if command == "CONF":
        vm.set_conf("disks", "16G[template=ext4]")
        assert vm._app._disks == "16G[template=ext4]"
    else:
        vm.kill()
    vm.run_next_step()
    vm.run_next_step()
    assert vm.calls == ["load_env", "load_env", "boot_delay"]


def test_conf_while_qemu_runs_applies_at_next_start():
    vm = make_vm()
    for _ in range(3):
        vm.run_next_step()  # up to start_qemu
    vm._qemu_process = object()  # qemu running
    vm.set_conf("disks", "16G[template=ext4]")
    assert vm.calls == ["load_env", "boot_delay", "start_qemu"]
    vm._step = 0  # what reset() does when qemu ends (VM reboot)
    vm.run_next_step()
    assert vm.calls[-1] == "load_env"
