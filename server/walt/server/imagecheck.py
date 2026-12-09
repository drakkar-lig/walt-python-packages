import argparse
import sys

from walt.server.tools import get_podman_client
from walt.server.vpn.features import get_vpn_links_issue


def check_labels(labels, required_models=(), required_vpn_links=()):
    """Check the labels of a new image. When it replaces an image in use,
    required_models and required_vpn_links are the node models and VPN
    links of the nodes booting it. Return None or an error message."""
    node_models = []
    if labels is not None and "walt.node.models" in labels:
        node_models = labels["walt.node.models"].split(",")
    if len(node_models) == 0:
        return ("The image is missing a 'LABEL walt.node.models=<models>' to"
                " indicate compatibility.")
    missing_models = sorted(set(required_models) - set(node_models))
    if len(missing_models) > 0:
        return ("The image you are replacing is booted by nodes of model(s) "
                + ", ".join(missing_models) + ", and the new image is not"
                " compatible with them (cf. 'LABEL walt.node.models').")
    issue = get_vpn_links_issue(required_vpn_links, labels)
    if issue is not None:
        return f"The image you are replacing {issue}"
    return None


def comma_list(s):
    return [item for item in s.split(",") if item != ""]


def run():
    parser = argparse.ArgumentParser(prog="walt-image-check")
    parser.add_argument("--required-models", type=comma_list, default=[])
    parser.add_argument("--required-vpn-links", type=comma_list, default=[])
    parser.add_argument("image", help="image name or id")
    args = parser.parse_args()
    p = get_podman_client()
    data = p.images.get_registry_data(args.image)
    error = check_labels(data.attrs["Labels"],
                         args.required_models, args.required_vpn_links)
    if error is not None:
        sys.stderr.write(f"FAILED: {error}\n")
        sys.exit(1)
    sys.stdout.write("OK\n")


if __name__ == "__main__":
    run()
