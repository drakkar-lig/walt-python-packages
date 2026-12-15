"""Unit tests of the commands sent to walt-virtual-node processes."""
from walt.server.processes.main.nodes.manager import NodesManager


class FakePopen:
    def __init__(self, stdin):
        self.stdin = stdin
        self.closed = False

    def close(self):
        self.closed = True


class FakeStdin:
    def __init__(self, broken=False):
        self.lines = []
        self.broken = broken

    def write(self, line):
        if self.broken:
            raise BrokenPipeError(32, "Broken pipe")
        self.lines.append(line)


class FakeListener:
    def close(self):
        pass


class FakeDevices:
    def get_device_info(self, mac):
        return f"node-info-{mac}"


class FakeNodesManager:
    # the NodesManager methods under test, with fake attributes
    _vnode_write = NodesManager._vnode_write
    vnode_hard_reboot = NodesManager.vnode_hard_reboot
    vnode_update_vm_setting = NodesManager.vnode_update_vm_setting
    vnode_console_input = NodesManager.vnode_console_input
    terminate_vnode_process = NodesManager.terminate_vnode_process

    def __init__(self, stdin):
        self._cleaning_up = False
        self.popen = FakePopen(stdin)
        self.vnodes = {"mac": (self.popen, FakeListener())}
        self.devices = FakeDevices()
        self.started = []

    def start_vnode(self, node):
        self.started.append(node)


def test_hard_reboot_of_live_vnode():
    stdin = FakeStdin()
    nodes = FakeNodesManager(stdin)
    nodes.vnode_hard_reboot("mac")
    assert stdin.lines == [b"KILL_VM\n"]
    assert nodes.started == []


def test_hard_reboot_restarts_ended_vnode_process():
    # walt-virtual-node may end on its own (e.g., it crashed when formatting
    # a disk with an obsolete template). The server main process used to
    # crash when writing to its stdin, at each boot timeout of the vnode.
    for stdin in (None, FakeStdin(broken=True)):
        nodes = FakeNodesManager(stdin)
        popen = nodes.popen
        nodes.vnode_hard_reboot("mac")
        assert popen.closed
        assert nodes.started == ["node-info-mac"]


def test_commands_to_ended_vnode_process_are_ignored():
    # e.g., "walt node config <vnode> disks=..." must still be possible, to
    # fix the configuration of a vnode whose process ended.
    for stdin in (None, FakeStdin(broken=True)):
        nodes = FakeNodesManager(stdin)
        nodes.vnode_update_vm_setting("mac", "disks", "8G[template=ext4]")
        nodes.vnode_console_input("mac", b"x")
        nodes.vnode_console_input("removed-mac", b"x")
        assert nodes.started == []
