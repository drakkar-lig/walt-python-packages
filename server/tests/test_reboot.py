"""Unit tests of the reboot workflow (reboot.py)."""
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


def run_defer_reboots(softreboot_errors, remaining):
    wf, mgr = FakeWorkflow(), FakeNodesManager()
    reboot.wf_defer_reboots(wf, mgr, nodes_recarray(*remaining),
                            softreboot_errors, "image change")
    assert wf.done
    return (wf.env["deferred"], mgr.netservices.deferred,
            tuple(wf.env["remaining_nodes"].name))


def test_remaining_booting_node_is_deferred():
    deferred, recorded, remaining = run_defer_reboots(
        {"rpi5": "node is not booted yet",
         "rpi4": "communication issue"},
        ("rpi5", "rpi4"))
    assert deferred == ("rpi5",)
    assert recorded == [("rpi5", "image change")]
    # rpi5 is no longer reported as a failure, rpi4 still is
    assert remaining == ("rpi4",)


def test_no_remaining_node_nothing_deferred():
    # e.g., PoE reboot worked
    deferred, recorded, remaining = run_defer_reboots(
        {"rpi5": "node is not booted yet"}, ())
    assert deferred == () and recorded == [] and remaining == ()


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
    remaining_nodes = nodes_recarray(*hardreboot_errors)
    reboot.wf_reply_requester(
        wf, requester, mgr, remaining_nodes, deferred, (),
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
        {"rpi1": "node is busy",
         "rpi2": "node is busy",
         "rpi3": "node is busy"},
        {"rpi3": "unknown lldp network position",
         "rpi4": "unknown lldp network position",   # soft reboot not tried
         "rpi1": "unknown lldp network position",
         "rpi2": "node seems not poe-powered"})
    assert result == "FAILED"
    assert sorted(err.splitlines()) == sorted([
        "Nodes rpi1 and rpi3: failed soft-reboot (node is busy) and "
        "poe-reboot (unknown lldp network position)",
        "Node rpi2: failed soft-reboot (node is busy) and "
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


# -- whole workflow

POE_ERROR = "unknown lldp network position"


class FakeServer:
    """Implements what the reboot workflow needs, and records the calls.
       The behavior of nodes is given by 'soft' (result of the soft-reboot
       request per node name), 'no_poe' (nodes which cannot be PoE-rebooted),
       'poweroff_ko' (nodes whose switch port cannot be powered off)."""
    def __init__(self, soft, no_poe=(), poweroff_ko=(), poe_off=()):
        self.soft, self.no_poe, self.poweroff_ko = soft, no_poe, poweroff_ko
        self.poe_off = poe_off
        self.logs = FakeLogs()
        self.calls, self.deferred = [], []
        self.blocking = None
        # all these objects are faked by this single one
        self.nodes = self.ev_loop = self.db = self.poe = self
        self.netservices = self.status_manager = self.powersave = self

    def reset_boot_retries(self, nodes):
        pass

    def handle_event(self, event, nodes):
        pass

    def plan_event(self, ts, callback):
        callback()

    def get_poe_off_macs(self):
        return [f"mac-{name}" for name in self.poe_off]

    def node_request(self, nodes, req, cb, cb_kwargs):
        results = {}
        for node in nodes:
            results.setdefault(self.soft[node.name], []).append(node)
        cb(results, **cb_kwargs)

    def vnode_hard_reboot(self, mac):
        self.calls.append(("vnode", mac))

    def change_nodes_bootup_status(self, nodes, booted, cause, method):
        self.calls += [(method, node.name) for node in nodes]

    def record_nodes_boot_start(self, nodes):
        pass

    def defer_reboot(self, nodes, cause):
        assert isinstance(nodes, np.recarray)
        self.deferred += list(nodes.name)

    def filter_poe_rebootable(self, nodes):
        mask = np.isin(nodes.name, list(self.no_poe))
        return (nodes[~mask], nodes[mask],
                {name: POE_ERROR for name in nodes[mask].name})

    def wf_nodes_set_poe(self, wf, nodes, poe_status, **env):
        assert len(nodes) > 0
        ko = () if poe_status else self.poweroff_ko
        mask = np.isin(nodes.name, list(ko))
        self.calls += [("on" if poe_status else "off", n.name) for n in nodes]
        wf.update_env(nodes_ok=nodes[~mask],
                      poe_errors={name: "snmp issue"
                                  for name in nodes[mask].name})
        wf.next()


def run_reboot(server, *names, virtual=(), hard_only=False, requester=None):
    base = nodes_recarray(*names)
    nodes = np.recarray(base.size, base.dtype.descr + [("virtual", object)])
    nodes[list(base.dtype.names)] = base
    nodes.virtual = [name in virtual for name in names]
    results = []
    reboot.reboot_nodes(results.append, server=server, requester=requester,
                        nodes=nodes, hard_only=hard_only,
                        reboot_cause="test")
    assert len(results) == 1    # the workflow went up to its end
    assert tuple(nodes.name) == names   # the caller's array is unchanged
    return results[0]


def test_workflow_mixed_set():
    # each node is handled by a different step. In particular, the PoE-reboot
    # of "poe" should not prevent deferring the reboot of "booting".
    server = FakeServer(
        soft={"soft": "OK", "vnode": "node is busy", "poe": "node is busy",
              "booting": reboot.MSG_NOT_BOOTED_YET},
        no_poe=("booting",))
    assert run_reboot(server, "soft", "booting", "vnode", "poe",
                      virtual=("vnode",)) == "OK"
    assert server.calls == [
        ("soft-reboot", "soft"),
        ("vnode", "mac-vnode"), ("vnode hard-reboot", "vnode"),
        ("off", "poe"), ("PoE hard-reboot", "poe"), ("on", "poe")]
    assert server.deferred == ["booting"]
    assert server.logs.errors == []


def test_workflow_failures_are_reported():
    server = FakeServer(
        soft={"poe": "node is busy", "nopoe": "node is busy",
              "switchko": "node is busy"},
        no_poe=("nopoe",), poweroff_ko=("switchko",))
    assert run_reboot(server, "poe", "nopoe", "switchko") == "FAILED"
    assert server.deferred == []
    assert server.logs.lines == ["Node poe: rebooted ok."]
    assert sorted(server.logs.errors) == [
        "Node nopoe: failed soft-reboot (node is busy) and "
        f"poe-reboot ({POE_ERROR})",
        "Node switchko: failed soft-reboot (node is busy) and "
        "poe-reboot (snmp issue)"]


def test_workflow_all_poweroffs_failed():
    server = FakeServer(soft={"rpi4": "node is busy"}, poweroff_ko=("rpi4",))
    assert run_reboot(server, "rpi4") == "FAILED"
    assert server.calls == [("off", "rpi4")]


def test_workflow_poe_already_off():
    # no soft-reboot request, just restore the power
    server = FakeServer(soft={}, poe_off=("rpi4",))
    assert run_reboot(server, "rpi4") == "OK"
    assert server.calls == [("on", "rpi4")]


def test_workflow_hard_only_is_not_deferred():
    # e.g., boot timeout: no soft-reboot tried
    server = FakeServer(soft={}, no_poe=("rpi4",))
    assert run_reboot(server, "rpi4", hard_only=True) == "FAILED"
    assert server.deferred == []
    assert server.logs.errors == [f"Node rpi4: failed poe-reboot ({POE_ERROR})"]


def test_workflow_client_hard_reboot():
    class HookRequester(FakeRequester):
        def has_hook(self, name):
            return name == "client_hard_reboot"

        def get_hard_reboot_method_name(self):
            return "kareboot3"

        def hard_reboot_nodes(self, macs):
            assert macs == ("mac-n1", "mac-n2")
            return ["mac-n2"], {"mac-n1": "site is down"}

    server, requester = FakeServer(soft={}), HookRequester()
    assert run_reboot(server, "n1", "n2", hard_only=True,
                      requester=requester) == "FAILED"
    assert server.calls == [("kareboot3", "n2")]
    assert requester.stdout.text == "Node n2: rebooted ok.\n"
    assert requester.stderr.text == "Node n1: failed kareboot3 (site is down)\n"
