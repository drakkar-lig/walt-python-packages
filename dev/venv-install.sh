#!/bin/bash
# Install python packages in a new virtual environment, without
# disturbing the processes running with the current one.
#
# Usage:
# $ dev/venv-install.sh install <wheel> [<wheel>...]
# $ dev/venv-install.sh cleanup
#
# "install" creates a new virtual environment .venvs/<date-time>, installs
# the wheels there, and then atomically replaces the symlink .venv with a
# symlink to it.
# "cleanup" removes the virtual environments of .venvs, except the one
# .venv points to: call it once the processes of the previous ones have
# ended (e.g., after walt-server-setup restarted the walt services).
#
# Running processes are not disturbed by the installation because the
# scripts of the new virtual environment (and thus sys.prefix and sys.path)
# refer to its real path .venvs/<date-time>, not to .venv: the processes
# started with the previous virtual environment still find their files
# in it, possibly loading modules late, until they end.
set -e

ROOT_DIR="$(cd "$(dirname "$0")/.."; pwd)"
VENV_LINK="$ROOT_DIR/.venv"
VENVS_DIR="$ROOT_DIR/.venvs"

install() {
    venv_name="$(date +%Y%m%d-%H%M%S)"
    new_venv="$VENVS_DIR/$venv_name"
    mkdir -p "$VENVS_DIR"
    echo "Installing in a new virtual environment at .venvs/$venv_name"
    # (prompt: the shell prompt of the activated venv shows ".venv", the
    # symlink to use, instead of the name of the real directory)
    python3 -m venv --prompt ".venv" "$new_venv"
    # if something fails, remove this incomplete virtual environment
    trap "rm -rf '$new_venv'" EXIT
    "$new_venv/bin/python" -m pip install -q --upgrade pip
    "$new_venv/bin/python" -m pip install -q "$@"
    trap - EXIT
    # a .venv directory created before this script existed: move it to
    # .venvs, so that "cleanup" removes it.
    if [ -d "$VENV_LINK" -a ! -L "$VENV_LINK" ]
    then
        mv "$VENV_LINK" "$VENVS_DIR/old-$venv_name"
    fi
    # replace the symlink atomically (rename(2))
    ln -sfn ".venvs/$venv_name" "$VENV_LINK.new"
    mv -T "$VENV_LINK.new" "$VENV_LINK"
}

cleanup() {
    [ -L "$VENV_LINK" ] || return 0
    current="$(readlink "$VENV_LINK")"
    for venv in "$VENVS_DIR"/*
    do
        if [ -d "$venv" -a ".venvs/$(basename "$venv")" != "$current" ]
        then
            echo "Removing previous virtual environment .venvs/$(basename "$venv")"
            rm -rf "$venv"
        fi
    done
}

case "$1" in
    install)
        shift
        [ $# -gt 0 ] || { echo "$0: no wheel to install" >&2; exit 1; }
        install "$@" ;;
    cleanup)
        cleanup ;;
    *)
        echo "Usage: $0 install <wheel> [<wheel>...] | cleanup" >&2
        exit 1 ;;
esac
