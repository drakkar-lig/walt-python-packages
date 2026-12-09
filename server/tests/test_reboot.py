"""Unit tests of the reboot workflow (reboot.py): deferred reboots."""
import numpy as np

from walt.server.processes.main.nodes import reboot


def nodes_recarray(*names):
    # nodes are given as a recarray, as returned by the database
    dt = np.dtype([("mac", object), ("name", object), ("ip", object)])
    return np.array([(f"mac-{name}", name, f"ip-{name}") for name in names],
                    dt).view(np.recarray)


class FakeNetServices:
    def __init__(self):
        self.deferred = []

    def defer_reboot(self, nodes, cause):
        self.deferred += [(node.name, cause) for node in nodes]


class FakeLogs:
    """Like the real logs (hub.log()), expects numpy arrays of lines."""
    def __init__(self):
        self.lines, self.errors = [], []

    def platform_log(self, stream, line=None, lines=None, error=False):
        assert stream == "nodes"
        if lines is None:
            lines = np.array([line])
        assert isinstance(lines, np.ndarray)
        (self.errors if error else self.lines).extend(lines)


class FakeNodesManager:
    def __init__(self):
        self.netservices = FakeNetServices()
        self.logs = FakeLogs()


class FakeWorkflow:
    def __init__(self):
        self.env = {}
        self.done = False

    def update_env(self, **kwargs):
        self.env.update(kwargs)

    def next(self):
        self.done = True


def run_defer_reboots(softreboot_errors, hardreboot_errors):
    wf, mgr = FakeWorkflow(), FakeNodesManager()
    nodes = nodes_recarray("rpi5", "rpi4", "rpi3")
    reboot.wf_defer_reboots(wf, nodes, mgr, softreboot_errors,
                            hardreboot_errors, "image change")
    assert wf.done
    return wf.env["deferred"], mgr.netservices.deferred


def test_booting_node_without_hard_reboot_is_deferred():
    hard_errors = {"rpi5": "unknown lldp network position",
                   "rpi4": "node seems not poe-powered"}
    deferred, recorded = run_defer_reboots(
        {"rpi5": "node is not booted yet",
         "rpi4": "communication issue, reboot the node"},
        hard_errors)
    assert deferred == ("rpi5",)
    assert recorded == [("rpi5", "image change")]
    # rpi5 is no longer reported as a failure, rpi4 still is
    assert hard_errors == {"rpi4": "node seems not poe-powered"}


def test_booting_node_hard_rebooted_is_not_deferred():
    # e.g., PoE reboot worked
    deferred, recorded = run_defer_reboots(
        {"rpi5": "node is not booted yet"}, {})
    assert deferred == () and recorded == []


class FakeStream:
    def __init__(self):
        self.text = ""

    def write(self, text):
        self.text += text


class FakeRequester:
    def __init__(self):
        self.stdout, self.stderr = FakeStream(), FakeStream()


def run_reply_requester(softreboot_errors, hardreboot_errors,
                        softrebooted=(), deferred=(), requester=True):
    wf, mgr = FakeWorkflow(), FakeNodesManager()
    requester = FakeRequester() if requester else None
    reboot.wf_reply_requester(
        wf, requester, mgr, False, deferred, (),
        softrebooted, (), softreboot_errors, hardreboot_errors,
        "PoE-reboot")
    assert wf.done
    if requester is None:
        return (wf.env["reboot_result"], "\n".join(mgr.logs.lines),
                "\n".join(mgr.logs.errors))
    return wf.env["reboot_result"], requester.stdout.text, requester.stderr.text


def test_reply_all_rebooted():
    result, out, err = run_reply_requester({"rpi3": "x"}, {},
                                           softrebooted=("rpi1", "rpi2"))
    assert result == "OK"
    assert out == "Nodes rpi1 and rpi2: rebooted ok.\n"
    assert err == ""


def test_reply_deferred():
    result, out, err = run_reply_requester({}, {}, deferred=("rpi5",))
    assert result == "OK"
    assert out == ("Node rpi5: still booting, will reboot when bootup "
                   "completes.\n")


def test_reply_errors_are_grouped():
    result, out, err = run_reply_requester(
        {"rpi1": "node is busy, retry later",
         "rpi2": "node is busy, retry later",
         "rpi3": "node is busy, retry later"},
        {"rpi3": "unknown lldp network position",
         "rpi4": "unknown lldp network position",   # soft reboot not tried
         "rpi1": "unknown lldp network position",
         "rpi2": "node seems not poe-powered"})
    assert result == "FAILED"
    assert sorted(err.splitlines()) == sorted([
        "Nodes rpi1 and rpi3: failed soft-reboot (node is busy, retry "
        "later) and poe-reboot (unknown lldp network position)",
        "Node rpi2: failed soft-reboot (node is busy, retry later) and "
        "poe-reboot (node seems not poe-powered)",
        "Node rpi4: failed poe-reboot (unknown lldp network position)"])


def test_reply_without_requester():
    # e.g., hard-reboot after a boot timeout: the errors go to the
    # platform logs
    result, out, err = run_reply_requester(
        {}, {"rpi4": "unknown lldp network position",
             "rpi5": "unknown lldp network position"},
        softrebooted=("rpi3",), requester=False)
    assert result == "FAILED"
    assert out == "Node rpi3: rebooted ok."
    assert err == ("Nodes rpi4 and rpi5: failed poe-reboot (unknown lldp "
                   "network position)")
