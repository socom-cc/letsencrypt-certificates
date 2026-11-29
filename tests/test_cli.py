import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from letsencrypt_certificates.cli import ConfigError, build_plan, load_config, make_command


class BuildPlanTests(unittest.TestCase):
    def test_multiple_vhosts_keep_their_document_roots(self):
        entry = {
            "name": "example",
            "vhosts": [
                {"docroot": "/var/www/one", "domains": ["example.com"]},
                {"docroot": "/var/www/two", "domains": ["static.example.com"]},
            ],
        }
        name, groups = build_plan(entry, 0)
        self.assertEqual(name, "example")
        self.assertEqual(
            groups,
            [
                (str(Path("/var/www/one").resolve()), ["example.com"]),
                (str(Path("/var/www/two").resolve()), ["static.example.com"]),
            ],
        )

    def test_disabled_certificate_is_skipped(self):
        self.assertIsNone(build_plan({"name": "off", "enabled": False}, 0))

    def test_disabled_vhost_is_skipped(self):
        entry = {
            "name": "example",
            "vhosts": [
                {"enabled": False, "docroot": "/var/www", "domains": ["example.com"]}
            ],
        }
        self.assertIsNone(build_plan(entry, 0))

    def test_semicolon_prefix_is_not_a_disable_syntax(self):
        entry = {
            "name": "example",
            "vhosts": [
                {"docroot": "/var/www", "domains": ["; example.com"]}
            ],
        }
        with self.assertRaisesRegex(ConfigError, "invalid domain name"):
            build_plan(entry, 0)

    def test_vhost_with_only_commented_domain_items_warns_and_is_skipped(self):
        yaml_text = """certificates:
  - name: example
    vhosts:
      - docroot: /var/www
        domains:
          # - commented.example.com
          # - www.commented.example.com
"""
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.yaml"
            config.write_text(yaml_text, encoding="utf-8")
            entry = load_config(config)[0]

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = build_plan(entry, 0)
        self.assertIsNone(result)
        self.assertIn("enabled but has no domains", stderr.getvalue())

    def test_vhost_with_no_domains_warns_and_is_skipped(self):
        entry = {"name": "example", "vhosts": [{"docroot": "/var/www", "domains": []}]}
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = build_plan(entry, 0)
        self.assertIsNone(result)
        self.assertIn("enabled but has no domains", stderr.getvalue())

    def test_old_domain_mapping_format_is_rejected(self):
        entry = {
            "name": "example",
            "vhosts": [
                {"docroot": "/var/www", "domains": [{"domain": "example.com", "enabled": True}]}
            ],
        }
        with self.assertRaisesRegex(ConfigError, "must be a string"):
            build_plan(entry, 0)

    def test_same_domain_with_different_roots_is_rejected(self):
        entry = {
            "name": "example",
            "vhosts": [
                {"docroot": "/var/www/one", "domains": ["example.com"]},
                {"docroot": "/var/www/two", "domains": ["example.com"]},
            ],
        }
        with self.assertRaises(ConfigError):
            build_plan(entry, 0)

    def test_command_contains_one_cert_name_and_each_webroot(self):
        command = make_command(
            "certbot",
            "example",
            [
                ("/var/www/main", ["example.com", "www.example.com"]),
                ("/var/www/static", ["static.example.com"]),
            ],
            "admin@example.com",
            True,
        )
        self.assertEqual(command.count("--cert-name"), 1)
        self.assertEqual(command.count("--webroot-path"), 2)
        self.assertIn("--dry-run", command)


class LoadConfigTests(unittest.TestCase):
    def test_load_yaml_file(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.yaml"
            config.write_text(
                "certificates:\n  - name: example\n    vhosts: []\n",
                encoding="utf-8",
            )
            self.assertEqual(load_config(config), [{"name": "example", "vhosts": []}])

    def test_sample_yaml_has_one_certificate_with_multiple_vhosts(self):
        project_root = Path(__file__).resolve().parents[1]
        entries = load_config(project_root / "certificates.example.yaml")
        self.assertEqual(len(entries), 1)
        name, groups = build_plan(entries[0], 0)
        self.assertEqual(name, "example-site")
        self.assertEqual(
            groups,
            [
                (str(Path("/var/www/site").resolve()), ["example.com", "www.example.com"]),
                (str(Path("/var/www/static").resolve()), ["static.example.com", "cdn.example.com"]),
            ],
        )

    def test_config_defaults_to_certificates_yaml_in_current_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "certificates.yaml"
            config.write_text(
                "certificates:\n"
                "  - name: cwd-config\n"
                "    vhosts:\n"
                "      - docroot: /var/www/example\n"
                "        domains: [example.com]\n",
                encoding="utf-8",
            )
            stdout = io.StringIO()
            # A relative default path is resolved from the process working directory.
            original_cwd = Path.cwd()
            try:
                os.chdir(directory)
                with mock.patch(
                    "sys.argv",
                    ["generate-certificates", "--email", "admin@example.com", "--plan-only"],
                ), contextlib.redirect_stdout(stdout):
                    from letsencrypt_certificates.cli import main
                    self.assertEqual(main(), 0)
            finally:
                os.chdir(original_cwd)
            self.assertIn("--cert-name cwd-config", stdout.getvalue())


class PrivilegeTests(unittest.TestCase):
    def test_certbot_execution_requires_root(self):
        from letsencrypt_certificates.cli import main

        stderr = io.StringIO()
        with mock.patch(
            "sys.argv",
            ["generate-certificates", "--email", "admin@example.com"],
        ), mock.patch("os.geteuid", return_value=1000), contextlib.redirect_stderr(stderr):
            self.assertEqual(main(), 2)

        self.assertIn("requires root privileges", stderr.getvalue())
        self.assertIn("sudo /usr/local/bin/generate-certificates", stderr.getvalue())

    def test_plan_only_does_not_require_root(self):
        from letsencrypt_certificates.cli import main

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "certificates.yaml"
            config.write_text(
                "certificates:\n"
                "  - name: unprivileged-plan\n"
                "    vhosts:\n"
                "      - docroot: /var/www/example\n"
                "        domains: [example.com]\n",
                encoding="utf-8",
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            args = [
                "generate-certificates", "--config", str(config),
                "--email", "admin@example.com", "--plan-only",
            ]
            with mock.patch("sys.argv", args), mock.patch("os.geteuid", return_value=1000), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(main(), 0)
            self.assertIn("--cert-name unprivileged-plan", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
