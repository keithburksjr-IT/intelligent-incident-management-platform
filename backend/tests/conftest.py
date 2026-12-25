"""Prevent test imports from silently selecting the demo database."""

import os

import pytest


def pytest_configure():
    if not os.environ.get("DATABASE_URL", "").strip():
        raise pytest.UsageError(
            "Export DATABASE_URL for a disposable PostgreSQL database before running "
            "pytest. The application default and .env file are ignored for this check."
        )
