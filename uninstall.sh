#!/usr/bin/env bash
set -Eeuo pipefail

INSTALL_DIR="/opt/letsencrypt-certificates"
COMMAND_PATH="/usr/local/bin/generate-certificates"
TARGET="$INSTALL_DIR/venv/bin/generate-certificates"

if [[ "${EUID}" -ne 0 ]]; then
    echo "ERROR: system-wide uninstallation requires root privileges." >&2
    echo "Run: sudo $0" >&2
    exit 1
fi

if [[ -L "$COMMAND_PATH" ]]; then
    current_target="$(readlink -- "$COMMAND_PATH")"
    if [[ "$current_target" == "$TARGET" ]]; then
        rm -- "$COMMAND_PATH"
        echo "Removed $COMMAND_PATH"
    else
        echo "Refusing to remove $COMMAND_PATH: it points outside the expected installation ($current_target)." >&2
        exit 1
    fi
elif [[ -e "$COMMAND_PATH" ]]; then
    echo "Refusing to remove $COMMAND_PATH: it is not a symbolic link." >&2
    exit 1
fi

if [[ -d "$INSTALL_DIR" && ! -L "$INSTALL_DIR" ]]; then
    rm -rf -- "$INSTALL_DIR"
    echo "Removed $INSTALL_DIR"
elif [[ -L "$INSTALL_DIR" ]]; then
    echo "Refusing to remove $INSTALL_DIR: it is a symbolic link." >&2
    exit 1
fi

echo "Uninstalled. Certbot certificates, renewal configuration, and /etc/letsencrypt were not modified."
