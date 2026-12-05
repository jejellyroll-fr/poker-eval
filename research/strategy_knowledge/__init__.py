"""Offline, consumer-neutral strategic knowledge artifacts."""

from .domain import BundleError, build_bundle, verify_bundle

__all__ = ["BundleError", "build_bundle", "verify_bundle"]
