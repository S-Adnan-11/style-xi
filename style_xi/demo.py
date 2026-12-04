"""A pre-trained fictional bundle. The application never fits on a page load."""

import hashlib
from pathlib import Path

from .artifacts import bounded_json, validate_bundle
from .storage import DataError

DEMO_SHA256 = "2af9c44dd56e2f8ef3d536c9e9d221c3d235d9c82334c74459719c24e711bf18"


def load_demo():
    raw = Path(__file__).with_name("demo_bundle.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != DEMO_SHA256:
        raise DataError("fictional_bundle_digest_mismatch")
    return validate_bundle(bounded_json(raw))
