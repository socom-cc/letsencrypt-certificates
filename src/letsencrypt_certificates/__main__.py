"""Allow running the package with python -m letsencrypt_certificates."""

from .cli import main

raise SystemExit(main())
