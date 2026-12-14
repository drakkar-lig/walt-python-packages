import datetime
import os
import subprocess
import sys
import time
from pathlib import Path
from walt.server.setup.exceptions import RetryLaterException

import apt
import apt.cache
import apt.progress.base
import apt_pkg

"""
See
https://raphaelhertzog.com/2010/09/21/debian-conffile-configuration-file-managed-by-dpkg
"""
DPKG_CONF_PATH = Path("/etc/dpkg/dpkg.cfg.d/local")
DPKG_CONF_CONTENT = """\
force-confdef
force-confold
"""


def package_is_installed(pname):
    cache = apt.cache.Cache()
    cache.open()
    return pname in cache


DPKG_UPDATES_DIR = Path("/var/lib/dpkg/updates")
APT_SANE_STATES = (
    apt_pkg.CURSTATE_INSTALLED,
    apt_pkg.CURSTATE_NOT_INSTALLED,
    apt_pkg.CURSTATE_CONFIG_FILES,
)
APT_REINSTREQ_STATES = (
    apt_pkg.INSTSTATE_REINSTREQ,
    apt_pkg.INSTSTATE_HOLD_REINSTREQ,
)


def get_apt_state_issues():
    """Return the issues which would make apt fail, as a list of strings."""
    issues = []
    # dpkg was interrupted ("dpkg --configure -a" not run since)
    if DPKG_UPDATES_DIR.exists() and any(DPKG_UPDATES_DIR.iterdir()):
        issues.append("dpkg was interrupted")
    apt_pkg.init()
    cache = apt_pkg.Cache(None)
    for pkg in cache.packages:
        if (pkg.current_state not in APT_SANE_STATES or
                pkg.inst_state in APT_REINSTREQ_STATES):
            issues.append(f"package {pkg.name} is not properly installed")
    broken_count = apt_pkg.DepCache(cache).broken_count
    if broken_count > 0:
        issues.append(f"{broken_count} package(s) have unmet dependencies")
    return issues


def get_debconf_selection(pname, selection_name):
    p = subprocess.run(f"debconf-show {pname}".split(), capture_output=True, text=True)
    for line in p.stdout.splitlines():
        if f"{selection_name}:" in line:
            if line.strip()[0] == "*":
                return " ".join(line.split()[2:])
            else:
                return None


def set_debconf_selection(pname, selection_name, selection_type, selection_value):
    debconf_selection = f"{pname} {selection_name} {selection_type} {selection_value}\n"
    subprocess.run(["debconf-set-selections"], input=debconf_selection, text=True)


def ensure_debconf_selection(pname, selection_name, selection_type, selection_value):
    if get_debconf_selection(pname, selection_name) != selection_value:
        set_debconf_selection(pname, selection_name, selection_type, selection_value)


def fix_dpkg_options():
    print("Tuning package manager for non-interactive use... ", end="")
    sys.stdout.flush()
    conf = DPKG_CONF_PATH
    if not conf.exists() or conf.read_text() != DPKG_CONF_CONTENT:
        conf.write_text(DPKG_CONF_CONTENT)
    ensure_debconf_selection("debconf", "debconf/priority", "select", "critical")
    os.environ["DEBIAN_FRONTEND"] = "noninteractive"
    print("done")


class AcquireProgress(apt.progress.base.AcquireProgress):
    def __init__(self, global_progress):
        self._global_progress = global_progress

    def fetch(self, item):
        percent = self.fetched_bytes * 100 // self.total_bytes
        self._global_progress.update_acquire(percent)

    def stop(self):
        self._global_progress.update_acquire(None)


class InstallProgress(apt.progress.base.InstallProgress):
    # voir /usr/lib/python3/dist-packages/apt/progress/base.py class InstallProgress
    def __init__(self, global_progress):
        apt.progress.base.InstallProgress.__init__(self)
        self._global_progress = global_progress
        self.saved_stdout = os.dup(1)
        self.log_file = self._global_progress.log_file

    def fork(self):
        pid = os.fork()
        if pid == 0:
            os.dup2(self.log_file.fileno(), 1)  # direct stdout to log file
            os.dup2(self.log_file.fileno(), 2)  # direct stderr to log file
        return pid

    def status_change(self, pkg, percent, status):
        self._global_progress.update_install(int(percent))

    def finishUpdate(self):  # alias, avoid 1 exception report level in case of issue
        self.finish_update()

    def finish_update(self):
        self._global_progress.update_install(100)
        self._global_progress.finish_install()

    def error(self, pkg, errormsg):
        self._global_progress.notify_error(errormsg)


class GlobalProgress:
    def __init__(self, label):
        self._label = label
        self._percent_acquire = None
        self._percent_install = 0
        self._errormsg = None
        timestamp_str = datetime.datetime.now().strftime("%m%d%y%H%M%S")
        self.log_file_path = Path(
                f"/var/log/walt/setup/walt-server-setup.{timestamp_str}.log")
        self.log_file_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_file = self.log_file_path.open("wb")
        os.set_inheritable(self.log_file.fileno(), True)
        self.acquire = AcquireProgress(self)
        self.install = InstallProgress(self)

    def update_acquire(self, percent):
        self._percent_acquire = percent
        self.print_status()

    def update_install(self, percent):
        self._percent_install = percent
        self.print_status()

    def finish_install(self):
        print(end="\r\n")
        if self._errormsg is not None:
            print("An error occured:", end="\r\n")
            print(self._errormsg, end="\r\n")
            self.log_file.close()
            print(f"check out log file for details: {self.log_file_path}", end="\r\n")
            raise Exception("Stopped because of apt process issue.")

    def print_status(self):
        status_line = f"{self._label}: {self._percent_install}%"
        if self._percent_acquire is not None:
            status_line += f" -- downloading {self._percent_acquire}%"
        else:
            status_line += " " * len(" -- downloading 100%")
        print(status_line, end="\r")

    def notify_error(self, errormsg):
        self._errormsg = errormsg


def get_apt_cache():
    Path("/var/cache/apt/archives/partial").mkdir(parents=True, exist_ok=True)
    cache = apt.cache.Cache()
    cache.open()
    return cache


def remove_packages(packages, purge=False):
    cache = get_apt_cache()
    modified = False
    # remove packages
    for pname in packages:
        if pname in cache:
            package = cache.get(pname)
            if package.is_installed:
                package.mark_delete(purge=purge)
                modified = True
    if modified:
        p = GlobalProgress("Removing obsolete OS packages")
        cache.commit(fetch_progress=p.acquire, install_progress=p.install)


def upgrade_and_install_packages(label, packages, upgrade_packets=False):
    # upgrade and install new packages
    cache = get_apt_cache()
    print(f"{label}: Reloading package cache... ", end="")
    sys.stdout.flush()
    tries=0
    while True:
        tries += 1
        try:
            cache.update()
            cache.open()
        except apt.cache.FetchFailedException:
            if tries == 3:
                print('failed')
                raise RetryLaterException()
            else:
                print('failed, will retry')
                time.sleep(1)
                continue
        print("done")
        break
    modified = False
    for pname in packages:
        package = cache.get(pname)
        if not package.is_installed:
            try:
                package.mark_install()
            except Exception as e:
                print(f"Failed to mark {pname} for installation!")
                print(e)
                raise
            modified = True
    if upgrade_packets:
        cache.upgrade(True)
        modified = True
    if modified:
        msg = (
            "Installing or upgrading OS packages"
            if upgrade_packets
            else "Installing OS packages"
        )
        p = GlobalProgress(f"{label}: {msg}")
        cache.commit(fetch_progress=p.acquire, install_progress=p.install)


def autoremove_packages():
    cache = get_apt_cache()
    # autoremove
    modified = False
    for p in cache:
        if p.is_auto_removable:
            p.mark_delete()
            modified = True
    if modified:
        p = GlobalProgress("Removing OS packages no longer needed")
        cache.commit(fetch_progress=p.acquire, install_progress=p.install)
