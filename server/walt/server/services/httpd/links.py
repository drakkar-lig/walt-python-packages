"""Resolution of the web links of exposed device ports.

The page http://<server>/links lists links of the form
http://<server>/links/<device>/tcp/<device-port>. The device port is
exposed on a server port (see "walt device config <device> expose=..."),
so these links redirect the browser to <proto>://<server>:<server-port>.

The service on the device may itself redirect to another protocol or
port, for instance from http on port 80 to https on port 443 (as nginx
does in the ChirpStack Gateway OS images). The browser cannot follow such
a redirect, since it targets a device port, not the server port where
it is exposed. So we follow it here, mapping the device ports to the
server ports, and we redirect the browser to the final service.
"""
import warnings
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests

PROBE_TIMEOUT = 5
MAX_REDIRECTS = 5
DEFAULT_PORTS = {"http": 80, "https": 443}


class LinkError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def host_part(host):
    # format a host name or IP address for use in a URL
    if ":" in host:
        return f"[{host}]"  # IPv6 address
    return host


def server_host_from_header(host_header):
    # remove the port part of the HTTP 'Host' header sent by the browser
    return urlsplit(f"//{host_header}").hostname


def _probe(probe_ip, server_port, path, server_host):
    """Send a request to the service exposed on <server_port>.

    We send the 'Host' header the browser would send, so that the
    redirects of the service refer to <server_host>.
    Return (protocol, response), or (None, None) if the service does not
    respond. Any HTTP response (even a 4xx error) determines the protocol.
    """
    headers = {"Host": f"{host_part(server_host)}:{server_port}"}
    with warnings.catch_warnings():
        warnings.simplefilter(
            "ignore", requests.urllib3.exceptions.InsecureRequestWarning)
        # check https first: a http request to an https service usually
        # gets an error response, but an https request to a http service
        # fails at the TLS handshake.
        for proto in ("https", "http"):
            url = f"{proto}://{host_part(probe_ip)}:{server_port}{path}"
            try:
                resp = requests.get(url, headers=headers, verify=False,
                                    allow_redirects=False, stream=True,
                                    timeout=PROBE_TIMEOUT)
            except requests.exceptions.RequestException:
                continue
            resp.close()
            return proto, resp
    return None, None


def _redirect_target(resp, url, server_host, server_port, dev_port):
    """If <resp> redirects to the same device, return (proto, port, path),
    where <port> is a device port. Otherwise return None."""
    if not resp.is_redirect:
        return None
    location = urljoin(url, resp.headers["Location"])
    parts = urlsplit(location)
    if parts.scheme not in DEFAULT_PORTS:
        return None
    if parts.hostname is None or \
            parts.hostname.lower() != server_host.lower():
        return None  # another host, the browser can follow this redirect
    if parts.port is None:
        port = DEFAULT_PORTS[parts.scheme]
    elif parts.port == server_port:
        port = dev_port  # the port of the 'Host' header we sent
    else:
        port = parts.port  # an explicit device port
    path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
    return parts.scheme, port, path


def resolve_link(dev_name, dev_port, dev_links, server_host,
                 probe_ip="127.0.0.1"):
    """Return the URL where the browser should be redirected.

    <dev_links> maps the exposed device ports to (server_port, label).
    <server_host> is the name or IP of this server, as known by the browser.
    Raise LinkError if the link cannot be resolved.
    """
    port, path = dev_port, "/"
    for _ in range(MAX_REDIRECTS + 1):
        link_info = dev_links.get(port)
        if link_info is None:
            if port == dev_port:
                raise LinkError(404, "This port is not exposed.")
            raise LinkError(404,
                f"{dev_name} redirects port {dev_port} to port {port}, "
                f"which is not exposed (see 'walt device config "
                f"{dev_name} expose=...').")
        server_port = link_info[0]
        proto, resp = _probe(probe_ip, server_port, path, server_host)
        if proto is None:
            raise LinkError(500,
                f"{dev_name} seems down or not responding on port {port}.")
        url = f"{proto}://{host_part(server_host)}:{server_port}{path}"
        target = _redirect_target(resp, url, server_host, server_port, port)
        if target is None:
            return url
        target_proto, target_port, target_path = target
        if (target_proto, target_port) == (proto, port):
            # redirect on the same service: let the browser follow it
            # (it may set cookies, for instance)
            return url
        port, path = target_port, target_path
    raise LinkError(500,
        f"Too many redirects from port {dev_port} of {dev_name}.")
