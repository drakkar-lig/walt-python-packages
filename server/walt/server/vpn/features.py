"""VPN features of images and VPN links of nodes (see vpn-boot.md)."""
import hashlib

# VPN features of an image (e.g., "sd-cache"), declared by the label
# walt.vpn.features (comma-separated list; no label means no feature).
VPN_FEATURES_LABEL = "walt.vpn.features"

# How a VPN node reaches the network (node setting "vpn.link"), and the
# VPN features an image must have to be booted this way. Over Wi-Fi, the
# firmware cannot HTTP-boot: the node boots from its SD card copy of the
# boot files, so the image must manage this cache too.
VPN_LINK_DEFAULT = "ethernet"
VPN_LINK_REQUIRED_FEATURES = {
    "ethernet": (),
    "wifi": ("sd-cache", "wifi-boot"),
}
VPN_LINKS = tuple(VPN_LINK_REQUIRED_FEATURES)

# Node setting "vpn.fallback": with "ethernet", a node whose vpn.link is
# not ethernet uses ethernet when its boot from the SD card fails (see
# vpn-boot.md).
VPN_FALLBACK_DEFAULT = "none"
VPN_FALLBACKS = ("none", "ethernet")


def parse_vpn_features(labels):
    features = labels.get(VPN_FEATURES_LABEL, "").split(",")
    return [f.strip() for f in features if f.strip() != ""]


def get_missing_vpn_features(vpn_link, labels):
    features = parse_vpn_features(labels)
    return [f for f in VPN_LINK_REQUIRED_FEATURES[vpn_link]
            if f not in features]


def get_vpn_links_issue(vpn_links, labels):
    """Check that an image (given its labels) can replace the image booted
    by nodes using the given VPN links. Return None or an error message,
    to be prefixed with the subject (e.g. "The image of free nodes ")."""
    for vpn_link in sorted(vpn_links):
        missing = get_missing_vpn_features(vpn_link, labels or {})
        if len(missing) > 0:
            return (f"is booted by nodes using vpn.link={vpn_link}, and the"
                    f" new image does not support this VPN link (missing VPN"
                    f" feature(s): {', '.join(missing)}).")
    return None


def get_wifi_psk_hex(ssid, passphrase):
    # WPA-PSK key derived from the passphrase (as wpa_passphrase does):
    # the node only receives this key, in hexadecimal.
    return hashlib.pbkdf2_hmac(
            "sha1", passphrase.encode(), ssid.encode(), 4096, 32).hex()
