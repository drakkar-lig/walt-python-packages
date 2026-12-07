from pathlib import Path

SETUP_INTF = "eth0"
WALT_INTF = "walt-net"
EXTERN_INTF = "walt-out"
DEFAULT_IMAGE = "default"
SNMP_TIMEOUT = 3
# exit code of walt-set-poe when it refuses to turn PoE off because
# another device than the expected one is connected to the switch port
POE_EXIT_CODE_OTHER_DEVICE = 2
WALT_DBNAME = "walt"
WALT_DBUSER = "root"
KEYS_DIR = Path("/var/lib/walt/keys")
# Types of the ssh keys of the server (to connect to nodes) and of the
# host keys of the nodes: one RSA key and one elliptic-curve key for
# each purpose (see walt.server.sshkeys).
SERVER_SSH_KEY_TYPES = ("ed25519", "rsa")
NODE_SSH_HOST_KEY_TYPES = ("ecdsa", "rsa")
SSH_NODE_COMMAND = (
    "ssh -o PreferredAuthentications=publickey "
        "-o IdentitiesOnly=yes "
        + "".join(f"-i {KEYS_DIR}/id_{key_type} "
                  for key_type in SERVER_SSH_KEY_TYPES) +
        "-o UserKnownHostsFile=/var/lib/walt/ssh/known_hosts.nodes "
        "-o HostKeyAlias=walt.node "
        "-o ConnectTimeout=20 "
        "-o ServerAliveInterval=5 "
)
SSH_DEVICE_COMMAND = "walt-device-ssh"
SERVER_SNMP_CONF = dict(version=2, community="private")
UNIX_SERVER_SOCK_PATH = "/var/run/walt/walt-server/walt-server.socket"
PODMAN_API_SOCK_PATH = "/run/walt/podman/podman.socket"
DHCPD_VAR_LIB_PATH = Path("/var/lib/walt/services/dhcpd")
DHCPD_DEVICES_FILE = DHCPD_VAR_LIB_PATH / "devices.pickle"
DHCPD_CTRL_SOCK_PATH = Path("/run/walt/dhcpd/dhcpd.sock")
DHCPD_HEARTBEAT_PERIOD = 4
HTTP_BOOT_SERVER_PRIV_KEY = Path("/var/lib/walt/http-boot/private.pem")
HTTP_BOOT_SERVER_PUB_KEY = Path("/var/lib/walt/http-boot/public.pem")
