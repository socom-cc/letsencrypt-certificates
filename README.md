# Let's Encrypt certificate generator

A small command-line utility that reads a YAML configuration containing certificate entries, virtual hosts, document roots, and domain names.
It invokes [Certbot](https://certbot.eff.org/) to request **one certificate for each enabled entry under `certificates`**.

Each certificate may include several virtual hosts.
Domains from each virtual host are associated with that vhost's own document root using Certbot's webroot authenticator.

## Requirements

- Linux with Bash
- Python 3.10 or newer, including Python virtual-environment support
- Certbot installed and available to root as `certbot` (or specify `--certbot-bin`)
- Web server configured to serve HTTP-01 challenge files from each configured document root
- Inbound TCP port 80 reachable by Let's Encrypt

On Debian/Ubuntu, install the operating-system requirements with:

```bash
sudo apt update
sudo apt install certbot python3 python3-venv
```

The installer installs PyYAML into a dedicated virtual environment and uses setuptools temporarily to install the application package.
Setuptools is removed after installation because it is not needed at runtime. Neither dependency is installed into system Python.
The server needs access to your configured Python package index (or an internal mirror) during installation.

## System-wide installation (production)

Extract the project archive, enter its directory, and run the installer as root:

```bash
cd letsencrypt-certificates
sudo ./install.sh
```

The installer:
1. Creates an isolated Python virtual environment at `/opt/letsencrypt-certificates/venv`.
2. Installs the application and its Python dependencies into that environment.
3. Creates `/usr/local/bin/generate-certificates` as a symlink to the virtual environment's command.
4. Ensures the installed application and dependencies are owned by `root:root` and are not writable by ordinary users.
5. Verifies the installed command can start.

The installer refuses to replace an unrelated file or symlink at `/usr/local/bin/generate-certificates`, 
and refuses to use a symlink for `/opt/letsencrypt-certificates` or its `venv` directory.
It does not edit any user's `~/.bashrc` or PATH. `/usr/local/bin` is normally in the system PATH; 
using the absolute command path is unambiguous, including under `sudo`.

The production command is:

```bash
sudo /usr/local/bin/generate-certificates --email admin@example.com
```

The command uses root privileges for every operation that invokes Certbot.  
The `--plan-only` option is read-only and can be run as an ordinary user.

### Upgrade

Extract the newer project version and run the installer again from its project directory:

```bash
sudo ./install.sh
```

The virtual environment is updated in place.  
The command path remains `/usr/local/bin/generate-certificates`.

### Uninstall

Run the included uninstaller as root:

```bash
sudo ./uninstall.sh
```

This removes `/usr/local/bin/generate-certificates` (only when it points to this project's installation) and `/opt/letsencrypt-certificates`.  
It does **not** remove certificates, Certbot renewal configuration, or anything under `/etc/letsencrypt`.

## Configuration

A complete example is included in [`certificates.example.yaml`](certificates.example.yaml).  
Copy it to `certificates.yaml` in the directory from which you plan to invoke the command, then customize it:

```bash
cp certificates.example.yaml certificates.yaml
```

The sample file contains one certificate entry with two virtual hosts, each using its own document root:

```yaml
certificates:
  - name: example-site
    enabled: true               # Optional; defaults to true
    vhosts:
      - enabled: true           # Optional; defaults to true
        docroot: /var/www/site
        domains:
          - example.com
          - www.example.com
          # - old.example.com    # Disabled (commented out)

      - enabled: true
        docroot: /var/www/static
        domains:
          - static.example.com
          - cdn.example.com
          # - old-static.example.com  # Disabled (commented out)
```

### Enable/disable rules

- A certificate entry with `enabled: false` is skipped entirely.
- A virtual host with `enabled: false` is skipped.
- To disable an individual domain, comment out its YAML list item with `#`, as shown above.  
  YAML comments are ignored when the configuration is loaded.
- Each item under `domains` must be a plain domain-name string.
- An omitted `enabled` field on a certificate or virtual host defaults to `true`.
- A warning is printed when an enabled virtual host has no domains.  
  For example, this happens when all domain list items have been commented out. That virtual host is skipped.
- A certificate entry with no remaining domains is skipped with a warning.

Each enabled certificate entry must have a unique `name`. It is used as Certbot's stable `--cert-name` value.  
Names may contain letters, numbers, dots, underscores, and hyphens.

Each configured domain must be assigned to an absolute `docroot` directory.  
A domain cannot be assigned to different document roots within the same certificate.  
Repeating the same domain with the same document root is harmless and is deduplicated.

Wildcard names such as `*.example.com` are not supported by this webroot/HTTP-01 workflow.  
Wildcard certificates require a DNS-01 challenge and a suitable DNS provider plugin.

## Usage

The configuration file is selected with `--config PATH`. 
When `--config` is omitted, the command reads `certificates.yaml` from the current working directory of the shell that invoked it. 
It does not look in the installation directory or in a hardcoded system path.

For production operations, pass `--email` explicitly.  
`sudo` commonly filters environment variables, so relying on `CERTBOT_EMAIL` may not work unless you deliberately preserve that variable.

### 1. Inspect the plan (no Certbot calls)

Run without `sudo`:

```bash
/usr/local/bin/generate-certificates \
  --config ./certificates.yaml \
  --email admin@example.com \
  --plan-only
```

`--plan-only` validates the configuration and prints the Certbot commands that would be run.  
It does not execute Certbot or change certificate files, and it does not require root privileges.

### 2. Test against Let's Encrypt staging

```bash
sudo /usr/local/bin/generate-certificates \
  --config /path/to/certificates.yaml \
  --email admin@example.com \
  --dry-run
```

This invokes Certbot's `--dry-run` mode, which tests the HTTP-01 challenge against the Let's Encrypt staging environment. 
It performs real validation requests but does not issue a trusted production certificate. Use this after checking the plan.

### 3. Request production certificates

```bash
sudo /usr/local/bin/generate-certificates \
  --config /path/to/certificates.yaml \
  --email admin@example.com
```

Certbot is invoked once for each enabled certificate entry that contains at least one active domain.  
For example, the sample entry `example-site` creates or updates the lineage under `/etc/letsencrypt/live/example-site/`.

When using `sudo`, the process normally keeps the caller's current working directory, 
so the default `certificates.yaml` path remains relative to the directory from which the command was launched. 
An absolute `--config` path is recommended for scheduled jobs and scripts.

### Useful options

```text
--config PATH       YAML configuration file (default: ./certificates.yaml in the current working directory)
--email ADDRESS     Let's Encrypt account email (or set CERTBOT_EMAIL; pass --email with sudo)
--plan-only         Validate and print commands without running Certbot (does not need root)
--dry-run           Test Certbot against Let's Encrypt staging (requires root)
--certbot-bin PATH  Certbot executable (default: certbot)
--help              Show all command-line options
```

## How multiple document roots are mapped

The tool preserves each virtual host's domain grouping. For example:

```yaml
certificates:
  - name: example
    vhosts:
      - docroot: /var/www/main
        domains:
          - example.com
          - www.example.com
      - docroot: /var/www/static
        domains:
          - static.example.com
```

The resulting Certbot arguments are equivalent to:

```bash
certbot certonly --webroot \
  -w /var/www/main -d example.com -d www.example.com \
  -w /var/www/static -d static.example.com \
  --non-interactive --agree-tos \
  --email admin@example.com --cert-name example
```

The `-w`/`--webroot-path` value applies to the domains that follow it, until another webroot path is specified.

## Renewal

Certbot normally installs a systemd timer or cron job as part of its installation on common Linux distributions.  
Check that renewal is scheduled and test it with:

```bash
sudo certbot renew --dry-run
```

This generator is intended for initial issuance and configuration changes.  
Use `certbot renew` for routine renewals; it uses the renewal configuration saved by Certbot.

## Notes and troubleshooting

- DNS for every active domain must resolve to this server before issuance.
- The web server must make `/.well-known/acme-challenge/` reachable over plain HTTP (port 80) from each configured document root.
- Certbot execution requires root privileges because Certbot manages system certificate locations such as `/etc/letsencrypt`. 
  The command checks this and exits with a helpful error if invoked without root; use `sudo /usr/local/bin/generate-certificates`.
- If Certbot is not found under `sudo`, pass its absolute path with `--certbot-bin`, for example `--certbot-bin /snap/bin/certbot` where applicable.
- The tool does not edit web-server virtual-host configuration, firewall rules, DNS, or Certbot renewal timers.

## Run the test suite

From the project directory, with PyYAML available:

```bash
python3 -m pip install PyYAML  # or install the OS package python3-yaml
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Credits

This tool was entierely generated with the help of an LLM.
Distributed under the MIT license.
