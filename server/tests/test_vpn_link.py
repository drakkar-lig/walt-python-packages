"""Unit tests of the VPN link of nodes (setting vpn.link, VPN over wifi)."""
from types import SimpleNamespace

import numpy as np

from walt.server.processes.main.settings import SettingsManager
from walt.server.processes.main.vpn import VPNManager
from walt.server.vpn.features import (
    get_missing_vpn_features,
    get_wifi_psk_hex,
)

WIFI_FEATURES = {"walt.vpn.features": "sd-cache,wifi-boot"}
IMAGES = {
    "u/rpi64-wifi:latest": SimpleNamespace(labels=WIFI_FEATURES),
    "u/rpi64-cache:latest": SimpleNamespace(
        labels={"walt.vpn.features": "sd-cache"}),
}


class FakeRequester:
    def __init__(self):
        self.stderr = SimpleNamespace(write=self.write_stderr)
        self.errors = ""

    def write_stderr(self, s):
        self.errors += s


def device_infos(*devices):
    # devices: (name, type, model, image, conf)
    dt = [("name", object), ("type", object), ("model", object),
          ("image", object), ("conf", object)]
    arr = np.empty(len(devices), dtype=dt).view(np.recarray)
    for i, d in enumerate(devices):
        arr[i] = d
    return arr


def settings_manager():
    server = SimpleNamespace(images=SimpleNamespace(store=IMAGES))
    return SettingsManager(server)


def check_vpn_link(infos, value, all_settings):
    requester = FakeRequester()
    ok = settings_manager().correct_vpn_link(
            requester, infos, "vpn.link", value, all_settings)
    return ok, requester.errors


def test_missing_vpn_features():
    assert get_missing_vpn_features("ethernet", {}) == []
    assert get_missing_vpn_features("wifi", {}) == ["sd-cache", "wifi-boot"]
    assert get_missing_vpn_features(
            "wifi", {"walt.vpn.features": "sd-cache"}) == ["wifi-boot"]
    assert get_missing_vpn_features("wifi", WIFI_FEATURES) == []


def test_wifi_psk_hex():
    # test vector of IEEE 802.11i (also given by wpa_passphrase)
    assert get_wifi_psk_hex("IEEE", "password") == (
        "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e")


def test_vpn_nodes_mask():
    infos = device_infos(
        ("rpi5", "node", "rpi-5-b", "u/rpi64-wifi:latest", {}),
        ("rpi4", "node", "rpi-4-b", "u/rpi64-wifi:latest", {}),
    )
    requester = FakeRequester()
    mask = settings_manager().mask_vpn_nodes(requester, infos, "vpn.link")
    assert list(mask) == [True, False]
    assert "rpi4" in requester.errors and "rpi-5-b" in requester.errors


def test_vpn_link_values():
    infos = device_infos(
        ("rpi5", "node", "rpi-5-b", "u/rpi64-cache:latest", {}))
    assert check_vpn_link(infos, "ethernet", {"vpn.link": "ethernet"})[0]
    ok, errors = check_vpn_link(infos, "5g", {"vpn.link": "5g"})
    assert not ok and "ethernet" in errors and "wifi" in errors


def test_vpn_link_wifi_requires_credentials():
    infos = device_infos(
        ("rpi5", "node", "rpi-5-b", "u/rpi64-wifi:latest", {}))
    ok, errors = check_vpn_link(infos, "wifi", {"vpn.link": "wifi"})
    assert not ok and "vpn.wifi.ssid" in errors
    # given in the same command
    assert check_vpn_link(infos, "wifi", {"vpn.link": "wifi",
                                          "vpn.wifi.ssid": "net",
                                          "vpn.wifi.psk": "secret123"})[0]
    # or previously defined
    infos.conf[0] = {"vpn.wifi.ssid": "net", "vpn.wifi.psk": "secret123"}
    assert check_vpn_link(infos, "wifi", {"vpn.link": "wifi"})[0]


def test_vpn_link_wifi_requires_image_features():
    conf = {"vpn.wifi.ssid": "net", "vpn.wifi.psk": "secret123"}
    infos = device_infos(
        ("rpi5", "node", "rpi-5-b", "u/rpi64-cache:latest", conf))
    ok, errors = check_vpn_link(infos, "wifi", {"vpn.link": "wifi"})
    assert not ok and "wifi-boot" in errors and "sd-cache" not in errors


def test_wifi_ssid_and_psk_values():
    sm, requester = settings_manager(), FakeRequester()
    assert sm.correct_wifi_ssid(requester, None, "vpn.wifi.ssid", "x" * 32, {})
    assert not sm.correct_wifi_ssid(requester, None, "vpn.wifi.ssid", "x" * 33, {})
    # 32 bytes, not 32 characters
    assert not sm.correct_wifi_ssid(requester, None, "vpn.wifi.ssid", "é" * 17, {})
    assert sm.correct_wifi_psk(requester, None, "vpn.wifi.psk", "a b-c_d!", {})
    assert not sm.correct_wifi_psk(requester, None, "vpn.wifi.psk", "short", {})
    assert not sm.correct_wifi_psk(requester, None, "vpn.wifi.psk", "x" * 64, {})
    assert not sm.correct_wifi_psk(requester, None, "vpn.wifi.psk", "pässword", {})


def test_wifi_psk_hidden_in_config_output():
    pprint = settings_manager().settings_table["vpn.wifi.psk"]["pretty_print"]
    assert pprint("secret123") == "<hidden>"


def vpn_manager(conf):
    vpn = VPNManager.__new__(VPNManager)
    vpn.get_vpn_node_info = lambda ip: SimpleNamespace(conf=conf)
    return vpn


def test_node_conf_vpn_link_and_wifi():
    vpn = vpn_manager({})
    assert vpn.get_vpn_link("192.168.0.2")["response_text"] == "ethernet"
    assert vpn.get_wifi_conf("192.168.0.2")["response_text"] == ""
    vpn = vpn_manager({"vpn.link": "wifi",
                       "vpn.wifi.ssid": "IEEE", "vpn.wifi.psk": "password"})
    assert vpn.get_vpn_link("192.168.0.2")["response_text"] == "wifi"
    ssid_hex, psk_hex = vpn.get_wifi_conf("192.168.0.2")[
            "response_text"].split(" ")
    assert bytes.fromhex(ssid_hex) == b"IEEE"
    assert psk_hex == get_wifi_psk_hex("IEEE", "password")


def test_node_conf_vpn_fallback():
    vpn = vpn_manager({})
    assert vpn.get_vpn_fallback("192.168.0.2")["response_text"] == "none"
    vpn = vpn_manager({"vpn.link": "wifi", "vpn.fallback": "ethernet"})
    assert vpn.get_vpn_fallback("192.168.0.2")["response_text"] == "ethernet"


def test_vpn_fallback_values():
    sm, requester = settings_manager(), FakeRequester()
    for value in ("none", "ethernet"):
        assert sm.correct_vpn_fallback(
                requester, None, "vpn.fallback", value, {})
    assert not sm.correct_vpn_fallback(
            requester, None, "vpn.fallback", "wired", {})
    assert "ethernet" in requester.errors


def test_node_conf_not_a_vpn_node():
    vpn = VPNManager.__new__(VPNManager)
    vpn.get_vpn_node_info = lambda ip: None
    assert vpn.get_vpn_link("192.168.0.3")["status"] == "KO"
    assert vpn.get_wifi_conf("192.168.0.3")["status"] == "KO"
    assert vpn.get_vpn_fallback("192.168.0.3")["status"] == "KO"


def check_node_boot(conf, image_fullname):
    from walt.server.processes.main.images.manager import NodeImageManager
    fake_manager = SimpleNamespace(store={
        name: SimpleNamespace(name=name.split("/")[1], labels=img.labels)
        for name, img in IMAGES.items()})
    nodes = [SimpleNamespace(name="rpi5", conf=conf)]
    requester = FakeRequester()
    ok = NodeImageManager._check_vpn_features(
            fake_manager, requester, nodes, {"rpi5": image_fullname})
    return ok, requester.errors


def test_node_boot_checks_vpn_features():
    # ethernet (default): any image
    assert check_node_boot({}, "u/rpi64-cache:latest")[0]
    wifi = {"vpn.link": "wifi"}
    assert check_node_boot(wifi, "u/rpi64-wifi:latest")[0]
    ok, errors = check_node_boot(wifi, "u/rpi64-cache:latest")
    assert not ok and "wifi-boot" in errors and "rpi64-cache" in errors


def test_vpn_eeprom_update_request():
    # walt node config with a vpn.* setting: booted nodes update their
    # EEPROM now (request VPN_UPDATE), the command reports the others
    from walt.server.processes.main.nodes.netservice import MSG_NOT_BOOTED_YET
    infos = device_infos(
            ("rpi5a", "node", "rpi-5-b", "u/rpi64-wifi:latest", {}),
            ("rpi5b", "node", "rpi-5-b", "u/rpi64-wifi:latest", {}),
            ("rpi5c", "node", "rpi-5-b", "u/rpi64-wifi:latest", {}))
    results = {"OK": [infos[0]], MSG_NOT_BOOTED_YET: [infos[1]],
               "KO flashing failed": [infos[2]]}
    requests = []

    def node_request(nodes, req, cb, cb_kwargs):
        requests.append((len(nodes), req))
        cb(results, **cb_kwargs)

    sm = settings_manager()
    sm.server.nodes = SimpleNamespace(
            netservices=SimpleNamespace(node_request=node_request))
    requester = FakeRequester()
    requester.stdout = SimpleNamespace(write=requester.write_stderr)
    requester.set_busy_label = lambda label: None
    requester.set_default_busy_label = lambda: None
    task = SimpleNamespace(result=None)
    task.return_result = lambda res: setattr(task, "result", res)
    sm.update_vpn_eeprom(requester, task, infos)
    assert requests == [(3, "VPN_UPDATE")]
    assert task.result is True
    out = requester.errors
    assert "rpi5a" not in out
    assert "not booted" in out and "rpi5b" in out
    assert "rpi5c now (flashing failed)" in out
    assert "Reboot node(s)" in out


def test_vpn_links_issue():
    from walt.server.vpn.features import get_vpn_links_issue
    cache = IMAGES["u/rpi64-cache:latest"].labels
    assert get_vpn_links_issue(set(), cache) is None
    assert get_vpn_links_issue({"ethernet"}, None) is None
    assert get_vpn_links_issue({"ethernet", "wifi"}, WIFI_FEATURES) is None
    issue = get_vpn_links_issue({"ethernet", "wifi"}, cache)
    assert issue.startswith("is booted by nodes using vpn.link=wifi")
    assert "wifi-boot" in issue and "sd-cache" not in issue


def get_vpn_links_using_image(images_of_nodes):
    # images_of_nodes: {image_fullname: [vpn_link or None, ...]}
    from walt.server.processes.main.nodes.manager import NodesManager

    def execute(query, args):
        default, image_fullname = args
        links = set(link or default
                    for link in images_of_nodes.get(image_fullname, []))
        return np.array([(link,) for link in links],
                        dtype=[("vpn_link", object)]).view(np.recarray)

    nm = NodesManager.__new__(NodesManager)
    nm.db = SimpleNamespace(execute=execute)
    return lambda image_fullname: NodesManager.get_vpn_links_using_image(
            nm, image_fullname)


def test_vpn_links_using_image():
    get_links = get_vpn_links_using_image(
            {"u/a:latest": [None, "wifi"], "u/b:latest": [None]})
    assert get_links("u/a:latest") == {"ethernet", "wifi"}
    assert get_links("u/b:latest") == {"ethernet"}
    assert get_links("u/c:latest") == set()


def check_clone_over(target_labels, in_use=True):
    # walt image clone --force over u/rpi64:latest, booted by a wifi node
    from walt.server.processes.blocking.images.clone import (
        verify_compatibility_issue,
    )
    store = {"u/rpi64:latest": SimpleNamespace(in_use=lambda: in_use)}
    nodes_manager = SimpleNamespace(
        get_node_models_using_image=lambda name: {"rpi-5-b"},
        get_vpn_links_using_image=get_vpn_links_using_image(
            {"u/rpi64:latest": ["wifi"]}),
    )
    requester = FakeRequester()
    res = verify_compatibility_issue(
            image_store=store, requester=requester,
            ws_image_fullname="u/rpi64:latest",
            target_node_models=["rpi-5-b"], target_labels=target_labels,
            nodes_manager=nodes_manager)
    return res is not False, requester.errors


def test_clone_over_image_in_use_checks_vpn_features():
    assert check_clone_over(WIFI_FEATURES) == (True, "")
    assert check_clone_over({}, in_use=False) == (True, "")
    ok, errors = check_clone_over(IMAGES["u/rpi64-cache:latest"].labels)
    assert not ok and "vpn.link=wifi" in errors and "wifi-boot" in errors


def test_build_check_options():
    from walt.server.processes.main.transfer import get_build_check_options
    assert get_build_check_options({}) == []
    assert get_build_check_options(
            {"required_models": "", "required_vpn_links": ""}) == []
    assert get_build_check_options(
            {"required_models": "rpi-4-b,rpi-5-b",
             "required_vpn_links": "ethernet,wifi"}) == [
            "--required-models", "rpi-4-b,rpi-5-b",
            "--required-vpn-links", "ethernet,wifi"]


def test_image_check_labels():
    # walt-image-check, also run when walt image build replaces an image
    from walt.server.imagecheck import check_labels
    labels = {"walt.node.models": "rpi-4-b,rpi-5-b", **WIFI_FEATURES}
    assert "missing a 'LABEL walt.node.models" in check_labels(None)
    assert "missing a 'LABEL walt.node.models" in check_labels(WIFI_FEATURES)
    assert check_labels(labels) is None
    assert check_labels(labels, ["rpi-5-b"], ["ethernet", "wifi"]) is None
    error = check_labels(labels, ["rpi-3-b", "rpi-5-b"], [])
    assert "model(s) rpi-3-b," in error
    labels["walt.vpn.features"] = "sd-cache"
    error = check_labels(labels, ["rpi-5-b"], ["ethernet", "wifi"])
    assert error.startswith("The image you are replacing is booted by nodes"
                            " using vpn.link=wifi")


class StopWorkflow(Exception):
    pass


def check_free_nodes_image(image_name, free_node_links):
    from walt.server.processes.main.images.manager import NodeImageManager
    images = {
        "waltplatform/rpi-5-b-default:latest": SimpleNamespace(labels={}),
        "u/rpi64-wifi:latest": IMAGES["u/rpi64-wifi:latest"],
        "u/rpi64-cache:latest": IMAGES["u/rpi64-cache:latest"],
    }

    class FakeStore(dict):
        def get_default_image_fullname(self, model):
            return f"waltplatform/{model}-default:latest"

        def get_free_image_fullname(self, model):
            return f"waltplatform/{model}-free:latest"

        def get_user_image_from_name(self, requester, name):
            return SimpleNamespace(fullname=f"u/{name}:latest",
                                   get_node_models=lambda: ["rpi-5-b"])

    def tag(src, dst):
        # the checks passed: stop here
        raise StopWorkflow(src)

    manager = SimpleNamespace(
        store=FakeStore(images),
        registry=SimpleNamespace(tag=tag),
        server=SimpleNamespace(
            devices=SimpleNamespace(
                get_multiple_device_info=lambda *args: [object()]),
            nodes=SimpleNamespace(
                get_vpn_links_using_image=get_vpn_links_using_image(
                    {"waltplatform/rpi-5-b-free:latest": free_node_links})),
        ),
    )
    requester = FakeRequester()
    requester.stdout = SimpleNamespace(write=lambda s: None)
    try:
        res = NodeImageManager.set_free_nodes_image(
            manager, requester, None, "rpi-5-b", image_name)
    except StopWorkflow:
        res = True
    return res is not False, requester.errors


def test_free_nodes_image_checks_vpn_features():
    assert check_free_nodes_image("default", [None]) == (True, "")
    assert check_free_nodes_image("rpi64-cache", []) == (True, "")
    assert check_free_nodes_image("rpi64-wifi", [None, "wifi"]) == (True, "")
    ok, errors = check_free_nodes_image("default", [None, "wifi"])
    assert not ok and "for free nodes" in errors and "wifi-boot" in errors
    ok, errors = check_free_nodes_image("rpi64-cache", ["wifi"])
    assert not ok and "wifi-boot" in errors
