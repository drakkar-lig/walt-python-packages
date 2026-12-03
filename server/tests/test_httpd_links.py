"""Unit tests of the resolution of web links (/links/<dev>/tcp/<port>).

Small local HTTP and HTTPS servers play the role of the services exposed
by a device, and a dict plays the role of its exposed ports
({device port: (server port, label)}).
"""
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from walt.server.services.httpd.links import (
    LinkError,
    resolve_link,
    server_host_from_header,
)

SERVER_HOST = "localhost"  # the server name, as known by the browser


class Handler(BaseHTTPRequestHandler):
    # self.server.routes: {path: (status, location or None)}

    def do_GET(self):
        status, location = self.server.routes.get(self.path, (404, None))
        if location is not None:
            # like nginx's "return 302 https://$host$request_uri":
            # '{host}' is the host of the 'Host' header, without its port
            host = self.headers["Host"].rsplit(":", 1)[0]
            location = location.format(host=host)
        self.send_response(status)
        if location is not None:
            self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def tls_context(tmp_path_factory):
    if shutil.which("openssl") is None:
        pytest.skip("openssl is needed to generate a certificate")
    d = tmp_path_factory.mktemp("tls")
    cert, key = d / "cert.pem", d / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                    "-nodes", "-subj", "/CN=localhost", "-days", "1",
                    "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


@pytest.fixture
def start_server(tls_context):
    servers = []

    def start(routes, tls=False):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        server.routes = routes
        if tls:
            server.socket = tls_context.wrap_socket(
                server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_address[1]

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def unused_port():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    server.server_close()
    return port


def test_http(start_server):
    port = start_server({"/": (200, None)})
    url = resolve_link("dev", 80, {80: (port, None)}, SERVER_HOST)
    assert url == f"http://localhost:{port}/"


def test_https(start_server):
    port = start_server({"/": (200, None)}, tls=True)
    url = resolve_link("dev", 443, {443: (port, None)}, SERVER_HOST)
    assert url == f"https://localhost:{port}/"


def test_https_error_status(start_server):
    # an https service answering with an error status is still https
    # (formerly, it was detected as http)
    port = start_server({}, tls=True)
    url = resolve_link("dev", 443, {443: (port, None)}, SERVER_HOST)
    assert url == f"https://localhost:{port}/"


def test_redirect_to_https_default_port(start_server):
    # the ChirpStack Gateway OS case: nginx on port 80 redirects to
    # https://$host$request_uri (implicit port 443)
    https_port = start_server({"/": (200, None)}, tls=True)
    http_port = start_server({"/": (302, "https://{host}/")})
    links = {80: (http_port, None), 443: (https_port, None)}
    url = resolve_link("dev", 80, links, SERVER_HOST)
    assert url == f"https://localhost:{https_port}/"


def test_redirect_to_explicit_device_port(start_server):
    port_8443 = start_server({"/app?x=1": (200, None)}, tls=True)
    http_port = start_server({"/": (301, "https://{host}:8443/app?x=1")})
    links = {80: (http_port, None), 8443: (port_8443, None)}
    url = resolve_link("dev", 80, links, SERVER_HOST)
    assert url == f"https://localhost:{port_8443}/app?x=1"


def test_redirect_to_unexposed_port(start_server):
    http_port = start_server({"/": (302, "https://{host}/")})
    with pytest.raises(LinkError) as e:
        resolve_link("dev", 80, {80: (http_port, None)}, SERVER_HOST)
    assert e.value.status == 404
    assert "redirects port 80 to port 443, which is not exposed" \
        in e.value.message


def test_redirect_same_service(start_server):
    # a redirect on the same service is left to the browser
    port = start_server({"/": (302, "/login"), "/login": (200, None)})
    url = resolve_link("dev", 80, {80: (port, None)}, SERVER_HOST)
    assert url == f"http://localhost:{port}/"


def test_redirect_other_host(start_server):
    port = start_server({"/": (302, "https://example.org/")})
    url = resolve_link("dev", 80, {80: (port, None)}, SERVER_HOST)
    assert url == f"http://localhost:{port}/"


def test_redirect_loop(start_server):
    # http on 80 and 8080 redirect to each other
    port_80 = start_server({"/": (302, "http://{host}:8080/")})
    port_8080 = start_server({"/": (302, "http://{host}/")})
    links = {80: (port_80, None), 8080: (port_8080, None)}
    with pytest.raises(LinkError) as e:
        resolve_link("dev", 80, links, SERVER_HOST)
    assert "Too many redirects" in e.value.message


def test_not_responding():
    with pytest.raises(LinkError) as e:
        resolve_link("dev", 80, {80: (unused_port(), None)}, SERVER_HOST)
    assert e.value.status == 500
    assert "not responding on port 80" in e.value.message


def test_port_not_exposed():
    with pytest.raises(LinkError) as e:
        resolve_link("dev", 80, {}, SERVER_HOST)
    assert e.value.status == 404


@pytest.mark.parametrize("header, host", [
    ("ibiza", "ibiza"),
    ("ibiza:80", "ibiza"),
    ("192.168.1.2:8080", "192.168.1.2"),
    ("[fe80::1]:80", "fe80::1"),
])
def test_server_host_from_header(header, host):
    assert server_host_from_header(header) == host
