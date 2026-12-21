"""Application exceptions. Messages must stay free of credentials."""

from __future__ import annotations


class ReconciliationError(Exception):
    """Base error for reconciliation workflows."""


class ConfigurationError(ReconciliationError):
    """Raised when required configuration is missing or invalid."""


class DataSourceError(ReconciliationError):
    """Raised when CRM or ERP records cannot be read."""


class StorageError(ReconciliationError):
    """Raised when a report cannot be stored or downloaded."""
