"""Unit tests of the PATH cleanup of walt-server-setup."""
from walt.server.setup.ossetup import remove_entries_of_venv_from_path_var


def test_remove_entries_of_venv_from_path_var(tmp_path):
    # .venv -> .venvs/<date-time> (see dev/venv-install.sh): walt-server-setup
    # runs with sys.prefix = the real path, while PATH may contain
    # .venv/bin (e.g., with this venv activated in the shell)
    real_venv = tmp_path / ".venvs" / "20261207-150648"
    (real_venv / "bin").mkdir(parents=True)
    (tmp_path / ".venv").symlink_to(".venvs/20261207-150648")
    path = f"{tmp_path}/.venv/bin:/usr/bin:{real_venv}/bin:/bin"
    for venv_prefix in (real_venv, tmp_path / ".venv"):
        assert remove_entries_of_venv_from_path_var(
            path, str(venv_prefix)) == "/usr/bin:/bin"
