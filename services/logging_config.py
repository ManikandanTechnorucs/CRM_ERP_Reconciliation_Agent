"""Structured logging setup."""

from __future__ import annotations

import logging


def configure_logging(level: str) -> None:
    """Configure process logging once."""
    numeric = getattr(logging, level.upper(), logging.INFO)
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=numeric,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )
    else:
        root.setLevel(numeric)
