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


class FakeNodesManager:
    def __init__(self):
        self.netservices = FakeNetServices()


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
