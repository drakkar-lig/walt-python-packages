"""Unit tests of the VPN features of images (label walt.vpn.features),
written in the boot files of Raspberry Pi 5 images at mount time."""
from walt.server.mount.setup import update_vpn_features
from walt.server.vpn.features import parse_vpn_features


def test_parse_vpn_features():
    assert parse_vpn_features({}) == []
    assert parse_vpn_features({"walt.vpn.features": ""}) == []
    assert parse_vpn_features({"walt.vpn.features": "sd-cache"}) == [
        "sd-cache"]
    assert parse_vpn_features(
        {"walt.vpn.features": " sd-cache, wifi-boot,"}) == [
        "sd-cache", "wifi-boot"]


def mount_path_with_rpi5_boot(tmp_path):
    (tmp_path / "boot" / "rpi-5-b").mkdir(parents=True)
    return tmp_path


def features_file(mount_path):
    return mount_path / "boot" / "rpi-5-b" / "walt-vpn-features"


def test_features_written(tmp_path):
    mount_path = mount_path_with_rpi5_boot(tmp_path)
    labels = {"walt.vpn.features": "sd-cache,wifi-boot"}
    update_vpn_features(str(mount_path), labels)
    assert features_file(mount_path).read_text() == "sd-cache\nwifi-boot\n"


def test_no_label_means_empty_file(tmp_path):
    # an empty file: no feature (a missing file: the server is older)
    mount_path = mount_path_with_rpi5_boot(tmp_path)
    update_vpn_features(str(mount_path), {})
    assert features_file(mount_path).read_text() == ""


def test_not_a_rpi5_image(tmp_path):
    update_vpn_features(str(tmp_path), {"walt.vpn.features": "sd-cache"})
    assert not (tmp_path / "boot").exists()


def test_idempotent(tmp_path):
    # setup() may run several times on the same files (network-persistent
    # nodes): the file is only rewritten when its content changes
    mount_path = mount_path_with_rpi5_boot(tmp_path)
    labels = {"walt.vpn.features": "sd-cache"}
    update_vpn_features(str(mount_path), labels)
    path = features_file(mount_path)
    mtime = path.stat().st_mtime_ns
    update_vpn_features(str(mount_path), labels)
    assert path.stat().st_mtime_ns == mtime
