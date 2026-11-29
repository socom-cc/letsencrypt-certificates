#!/usr/bin/env bash
set -Eeuo pipefail

# System-wide installation. The venv and all installed Python code are owned
# by root and are not writable by ordinary users.
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
INSTALL_DIR="/opt/letsencrypt-certificates"
VENV_DIR="$INSTALL_DIR/venv"
COMMAND_PATH="/usr/local/bin/generate-certificates"
TARGET="$VENV_DIR/bin/generate-certificates"

if [[ "${EUID}" -ne 0 ]]; then
    echo "ERROR: system-wide installation requires root privileges." >&2
    echo "Run: sudo $0" >&2
    exit 1
fi

if [[ ! -f "$PROJECT_DIR/pyproject.toml" || ! -d "$PROJECT_DIR/src/letsencrypt_certificates" ]]; then
    echo "ERROR: project packaging files are missing from $PROJECT_DIR." >&2
    echo "Run install.sh from the extracted letsencrypt-certificates project directory." >&2
    exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 is required." >&2
    exit 1
fi

if ! python3 -c 'import venv' >/dev/null 2>&1; then
    echo "ERROR: Python venv support is missing. On Debian/Ubuntu, install it with:" >&2
    echo "  sudo apt install python3-venv" >&2
    exit 1
fi

# Refuse symlinked installation locations so the privileged installer cannot
# unexpectedly write outside the documented system directories.
if [[ -L "$INSTALL_DIR" ]]; then
    echo "ERROR: $INSTALL_DIR is a symbolic link; refusing to install there." >&2
    exit 1
fi
if [[ -L "$VENV_DIR" ]]; then
    echo "ERROR: $VENV_DIR is a symbolic link; refusing to install there." >&2
    exit 1
fi

if [[ -e "$COMMAND_PATH" && ! -L "$COMMAND_PATH" ]]; then
    echo "ERROR: $COMMAND_PATH already exists and is not a symbolic link; refusing to replace it." >&2
    exit 1
fi
if [[ -L "$COMMAND_PATH" ]]; then
    current_target="$(readlink -- "$COMMAND_PATH")"
    if [[ "$current_target" != "$TARGET" ]]; then
        echo "ERROR: $COMMAND_PATH already points to another target ($current_target); refusing to replace it." >&2
        exit 1
    fi
fi

umask 022
install -d -o root -g root -m 0755 "$INSTALL_DIR"

# Protect any existing installation before updating it. The fixed path is
# reserved for this application; all of its contents must be root-owned.
chown -R root:root "$INSTALL_DIR"
chmod -R go-w "$INSTALL_DIR"

python3 -m venv "$VENV_DIR"
PIP_DISABLE_PIP_VERSION_CHECK=1 "$VENV_DIR/bin/python" -m pip install --upgrade \
    "setuptools>=68" "PyYAML>=6.0,<7"
PIP_DISABLE_PIP_VERSION_CHECK=1 "$VENV_DIR/bin/python" -m pip install \
    --no-build-isolation --no-deps --force-reinstall "$PROJECT_DIR"
# Setuptools is needed only to build/install this project; it is not a runtime
# dependency, so remove it from the production environment afterward.
PIP_DISABLE_PIP_VERSION_CHECK=1 "$VENV_DIR/bin/python" -m pip uninstall --yes setuptools

if [[ ! -x "$TARGET" ]]; then
    echo "ERROR: installation did not create the expected command: $TARGET" >&2
    exit 1
fi

# Ensure the executable and all of its dependencies are root-owned and cannot
# be changed by unprivileged users after installation.
chown -R root:root "$INSTALL_DIR"
chmod -R go-w "$INSTALL_DIR"
ln -sfn "$TARGET" "$COMMAND_PATH"
chown -h root:root "$COMMAND_PATH"

# Verify the installed entry point before reporting success.
"$COMMAND_PATH" --help >/dev/null

cat <<EOF2
Installed successfully.

Command: $COMMAND_PATH
Application and virtual environment: $INSTALL_DIR
Ownership: root:root (not writable by ordinary users)

Certificate operations that invoke Certbot must be run as root, for example:
  sudo $COMMAND_PATH --config /path/to/certificates.yaml --email admin@example.com

The --plan-only option can be run without sudo.
EOF2
