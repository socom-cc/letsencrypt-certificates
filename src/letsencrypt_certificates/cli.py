#!/usr/bin/env python3
"""Issue one Let's Encrypt certificate per enabled `certificates` entry."""

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    print(
        "ERROR: PyYAML is required. Install it with: "
        "sudo apt install python3-yaml  (or: python3 -m pip install PyYAML)",
        file=sys.stderr,
    )
    raise SystemExit(2)


DEFAULT_CONFIG = Path("certificates.yaml")
LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
CERT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ConfigError(Exception):
    """Raised when a certificate entry is invalid."""


def enabled(item: dict[str, Any], context: str) -> bool:
    """Return an entry's enabled flag; an omitted flag defaults to True."""
    value = item.get("enabled", True)
    if not isinstance(value, bool):
        raise ConfigError(f"{context}: 'enabled' must be true or false")
    return value


def normalise_domain(value: Any, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{context}: domain must be a non-empty string")

    domain = value.strip().rstrip(".").lower()
    if domain.startswith("*."):
        raise ConfigError(
            f"{context}: wildcard domain {domain!r} cannot be validated with "
            "the HTTP-01 webroot method; use a DNS-01 challenge instead"
        )

    try:
        # Convert internationalised names to the ASCII form Certbot expects.
        domain = domain.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ConfigError(f"{context}: invalid internationalised domain: {value!r}") from exc

    labels = domain.split(".")
    if len(domain) > 253 or len(labels) < 2 or any(
        len(label) > 63 or not LABEL_RE.fullmatch(label) for label in labels
    ):
        raise ConfigError(f"{context}: invalid domain name: {value!r}")
    return domain


def load_config(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError("the YAML document must contain a top-level mapping")
    certificates = data.get("certificates")
    if not isinstance(certificates, list):
        raise ConfigError("top-level 'certificates' must be a YAML list")
    return certificates


def build_plan(entry: dict[str, Any], index: int) -> tuple[str, list[tuple[str, list[str]]]] | None:
    context = f"certificates[{index}]"

    if not enabled(entry, context):
        print(f"INFO: {context} is disabled; skipping")
        return None

    name = entry.get("name")
    if not isinstance(name, str) or not CERT_NAME_RE.fullmatch(name):
        raise ConfigError(
            f"{context}: 'name' must start with a letter/number and contain only "
            "letters, numbers, '.', '_' or '-'; it is used as Certbot's --cert-name"
        )

    vhosts = entry.get("vhosts")
    if not isinstance(vhosts, list):
        raise ConfigError(f"{context} ({name}): 'vhosts' must be a YAML list")

    # Keep vhost grouping so each set of -d arguments follows its own -w path.
    groups: list[tuple[str, list[str]]] = []
    domain_to_root: dict[str, str] = {}

    for vhost_index, vhost in enumerate(vhosts):
        vhost_context = f"{context} ({name}) vhosts[{vhost_index}]"
        if not isinstance(vhost, dict):
            raise ConfigError(f"{vhost_context} must be a mapping")
        if not enabled(vhost, vhost_context):
            continue

        raw_domains = vhost.get("domains", [])
        if raw_domains is None:
            raw_domains = []
        if not isinstance(raw_domains, list):
            raise ConfigError(f"{vhost_context}: 'domains' must be a YAML list")

        active_domains: list[str] = []
        has_domain = False
        for domain_index, raw_domain in enumerate(raw_domains):
            domain_context = f"{vhost_context} domains[{domain_index}]"
            if not isinstance(raw_domain, str):
                raise ConfigError(f"{domain_context} must be a string")

            if not raw_domain.strip():
                print(
                    f"WARNING: {domain_context} is empty; ignoring it",
                    file=sys.stderr,
                )
                continue

            domain = normalise_domain(raw_domain, domain_context)
            has_domain = True
            raw_root = vhost.get("docroot")
            if not isinstance(raw_root, str) or not raw_root.strip():
                raise ConfigError(
                    f"{vhost_context}: a domain exists, but 'docroot' is missing"
                )
            root_path = Path(raw_root).expanduser()
            if not root_path.is_absolute():
                raise ConfigError(f"{vhost_context}: docroot must be an absolute path: {raw_root!r}")
            docroot = str(root_path.resolve())

            previous_root = domain_to_root.get(domain)
            if previous_root is not None:
                if previous_root != docroot:
                    raise ConfigError(
                        f"{vhost_context}: domain {domain!r} is assigned to multiple "
                        f"document roots ({previous_root!r} and {docroot!r})"
                    )
                # Same domain and same root: include it only once in the certificate.
                continue

            domain_to_root[domain] = docroot
            active_domains.append(domain)

        if not has_domain:
            # Empty or commented-out YAML domain entries are not active domains.
            print(
                f"WARNING: {vhost_context} is enabled but has no domains; skipping it",
                file=sys.stderr,
            )
            continue

        # A domain already included from another vhost with the same docroot
        # needs no additional -w/-d pair.
        if active_domains:
            groups.append((docroot, active_domains))

    if not groups:
        print(f"WARNING: certificate {name!r} has no domains; skipping it", file=sys.stderr)
        return None

    return name, groups


def make_command(
    certbot: str,
    name: str,
    groups: list[tuple[str, list[str]]],
    email: str,
    certbot_dry_run: bool,
) -> list[str]:
    command = [
        certbot,
        "certonly",
        "--non-interactive",
        "--agree-tos",
        "--email",
        email,
        "--cert-name",
        name,
        "--webroot",
    ]
    for docroot, domains in groups:
        command.extend(["--webroot-path", docroot])
        for domain in domains:
            command.extend(["--domain", domain])
    if certbot_dry_run:
        command.append("--dry-run")
    return command


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate one Let's Encrypt certificate per enabled config entry."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="YAML config file (default: certificates.yaml in the current working directory)",
    )
    parser.add_argument(
        "--email",
        default=os.environ.get("CERTBOT_EMAIL"),
        help="email address for Let's Encrypt (or set CERTBOT_EMAIL)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="run Certbot against its staging environment; no trusted certificate is saved",
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="validate the config and print the commands without running Certbot",
    )
    parser.add_argument("--certbot-bin", default="certbot", help="Certbot executable (default: certbot)")
    args = parser.parse_args()

    if not args.email:
        parser.error("--email is required (or set the CERTBOT_EMAIL environment variable)")

    # Planning is read-only and can be run as an ordinary user. Certbot itself
    # manages privileged system locations such as /etc/letsencrypt, so every
    # operation that invokes Certbot must run with root privileges.
    if not args.plan_only and os.geteuid() != 0:
        print(
            "ERROR: Certbot execution requires root privileges. "
            "Run this command with sudo, for example: "
            "sudo /usr/local/bin/generate-certificates --email admin@example.com",
            file=sys.stderr,
        )
        return 2

    try:
        entries = load_config(args.config)
    except ConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    plans: list[tuple[str, list[tuple[str, list[str]]]]] = []
    seen_names: set[str] = set()
    errors = 0

    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            print(f"ERROR: certificates[{index}] must be a mapping", file=sys.stderr)
            errors += 1
            continue
        try:
            plan = build_plan(entry, index)
            if plan is None:
                continue
            name, groups = plan
            if name in seen_names:
                raise ConfigError(f"duplicate enabled certificate name: {name!r}")
            seen_names.add(name)

            if not args.plan_only:
                for docroot, _ in groups:
                    if not Path(docroot).is_dir():
                        raise ConfigError(f"certificate {name!r}: docroot does not exist or is not a directory: {docroot}")

            plans.append(plan)
        except (ConfigError, OSError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            errors += 1

    if not plans:
        print("No certificates to process.")
        return 1 if errors else 0

    certbot_path = args.certbot_bin
    if not args.plan_only:
        found = shutil.which(args.certbot_bin)
        if found is None:
            print(f"ERROR: Certbot executable not found: {args.certbot_bin}", file=sys.stderr)
            return 2
        certbot_path = found

    for name, groups in plans:
        command = make_command(certbot_path, name, groups, args.email, args.dry_run)
        print(f"\n[{name}] {shlex.join(command)}", flush=True)

        if args.plan_only:
            continue

        result = subprocess.run(command, check=False)
        if result.returncode != 0:
            print(
                f"ERROR: Certbot failed for {name!r} with exit code {result.returncode}",
                file=sys.stderr,
            )
            errors += 1
        else:
            print(f"SUCCESS: Certbot completed for {name!r}")

    if args.plan_only:
        print("\nPlan only: Certbot was not run and no files were changed.")
    elif args.dry_run:
        print("\nCertbot staging dry run completed; no trusted certificates were issued.")

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
