from copy import deepcopy
import hashlib
import io
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from style_xi import assets
from style_xi.storage import DataError, digest


def raster(width=48, height=64, format_name="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "#25354A").save(buffer, format=format_name)
    return buffer.getvalue()


def entry(raw=None):
    raw = raster() if raw is None else raw
    sha = hashlib.sha256(raw).hexdigest()
    return {"asset_id": "invented-player-1", "person_id": "invented:1",
            "source_url": "https://portraits.example.test/photo.png",
            "source_page": "https://portraits.example.test/source", "creator": "Invented photographer",
            "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            "attribution": "Invented photographer / CC BY 4.0", "retrieved_at": "2026-12-03T12:00:00Z",
            "sha256": sha, "file_name": sha + ".raster", "width": 48, "height": 64, "format": "PNG",
            "status": "approved", "export_allowed": True, "portrait_date": None}


class FakeResponse:
    def __init__(self, raw, status=200, headers=None):
        self.stream = io.BytesIO(raw)
        self.status = status
        self.headers = headers or {"Content-Type": "image/png", "Content-Length": str(len(raw))}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, size):
        return self.stream.read(size)


class FakeConnection:
    response = None
    def __init__(self, *args):
        pass
    def request(self, *args, **kwargs):
        pass
    def getresponse(self):
        return self.response
    def close(self):
        pass


class PortraitTests(unittest.TestCase):
    def test_manifest_binds_external_digest_and_exact_source_person(self):
        value = {"schema_version": 1, "kind": "style_xi_portraits", "assets": [entry()]}
        self.assertEqual(assets.validate_manifest(value, expected_sha256=digest(value)), value)
        changed = deepcopy(value)
        changed["assets"][0]["person_id"] = "invented:2"
        with self.assertRaisesRegex(DataError, "digest_mismatch"):
            assets.validate_manifest(changed, expected_sha256=digest(value))
        value["assets"].append(entry())
        with self.assertRaisesRegex(DataError, "duplicate_identity"):
            assets.validate_manifest(value)

    def test_valid_cached_portrait_offline_and_revoked_corrupt_missing_fallback(self):
        raw, value = raster(), entry()
        with tempfile.TemporaryDirectory() as root:
            with patch("socket.create_connection", side_effect=AssertionError("offline")):
                assets.store_portrait(root, value, raw)
                self.assertEqual(assets.load_portrait(root, value, "invented:1"), raw)
                self.assertIsNone(assets.load_portrait(root, value, "invented:2"))
                self.assertIsNone(assets.load_portrait(root, value, "invented:1", revoked=[value["asset_id"]]))
                self.assertIsNone(assets.load_portrait(root, dict(value, status="revoked"), "invented:1"))
                (Path(root) / value["file_name"]).write_bytes(b"corrupt")
                self.assertIsNone(assets.load_portrait(root, value, "invented:1"))
                with self.assertRaisesRegex(DataError, "existing_asset_conflict"):
                    assets.store_portrait(root, value, raw)
                (Path(root) / value["file_name"]).unlink()
                self.assertIsNone(assets.load_portrait(root, value, "invented:1"))

    def test_path_escape_svg_oversize_and_mismatched_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("../escape.png", "C:\\escape.png", "x/y", "x:y", "/absolute"):
                with self.subTest(name=name), self.assertRaises(DataError):
                    assets.store_portrait(root, dict(entry(), file_name=name), raster())
            with self.assertRaisesRegex(DataError, "metadata_mismatch"):
                assets.store_portrait(root, dict(entry(), width=100), raster())
        for raw in (b'<svg onload="alert(1)"></svg>', b"<html>bad</html>", b"x" * (assets.MAX_ASSET_BYTES + 1), b""):
            with self.assertRaises(DataError):
                assets.validate_raster(raw)
        with self.assertRaises(DataError):
            assets.validate_raster(raster(4097, 1))

    def test_jpeg_media_type_does_not_make_multiframe_mpo_safe(self):
        buffer = io.BytesIO()
        Image.new("RGB", (16, 16)).save(buffer, format="MPO", save_all=True,
                                         append_images=[Image.new("RGB", (16, 16))])
        with self.assertRaisesRegex(DataError, "unsupported_raster"):
            assets.validate_raster(buffer.getvalue())

    def test_symlink_escape_is_rejected_if_platform_allows_links(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as other:
            raw, value = raster(), entry()
            target = Path(other) / "portrait.png"
            target.write_bytes(raw)
            try:
                (Path(root) / value["file_name"]).symlink_to(target)
            except OSError:
                self.skipTest("symlink creation unavailable")
            self.assertIsNone(assets.load_portrait(root, value, "invented:1"))
            with self.assertRaises(DataError):
                assets.store_portrait(root, value, raw)

    def test_operator_download_rejects_non_https_tracking_and_unlisted_hosts_before_transport(self):
        for url in ("http://portraits.example.test/a", "https://evil.test/a",
                    "https://portraits.example.test/a?track=1", "https://u:p@portraits.example.test/a",
                    "https://portraits.example.test:8443/a", "https://portraits.example.test./a"):
            with self.subTest(url=url), patch("socket.getaddrinfo", side_effect=AssertionError("no DNS")), \
                    self.assertRaises(DataError):
                assets.download_portrait(url, {"portraits.example.test"})

    def test_private_and_mixed_dns_answers_rejected(self):
        for address in ("127.0.0.1", "10.1.1.1", "169.254.169.254", "::1", "192.0.2.1"):
            answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]
            with patch("socket.getaddrinfo", return_value=answer), self.assertRaises(DataError):
                assets._addresses("portraits.example.test")
        with self.assertRaises(DataError):
            assets._addresses("8.8.8.8")
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))
                   for address in ("8.8.8.8", "127.0.0.1")]
        with patch("socket.getaddrinfo", return_value=answers), self.assertRaises(DataError):
            assets._addresses("portraits.example.test")

    def test_download_size_type_and_redirect_boundaries(self):
        raw = raster()
        with patch.object(assets, "_addresses", return_value=["8.8.8.8"]), \
                patch.object(assets, "_PinnedHTTPSConnection", FakeConnection):
            FakeConnection.response = FakeResponse(raw)
            self.assertEqual(assets.download_portrait(entry()["source_url"], {"portraits.example.test"}), raw)
            for response in (
                    FakeResponse(raw, headers={"Content-Type": "image/svg+xml"}),
                    FakeResponse(raw, headers={"Content-Type": "image/png", "Content-Length": str(assets.MAX_ASSET_BYTES + 1)}),
                    FakeResponse(raw, headers={"Content-Type": "image/jpeg"}),
                    FakeResponse(b"x" * (assets.MAX_ASSET_BYTES + 1), headers={"Content-Type": "image/png"}),
                    FakeResponse(raw, status=302, headers={"Location": "https://127.0.0.1/a"}),
                    FakeResponse(raw, status=302, headers={"Location": "/again.png"}),
                    FakeResponse(raw, status=404)):
                FakeConnection.response = response
                with self.assertRaises(DataError):
                    assets.download_portrait(entry()["source_url"], {"portraits.example.test"})

    def test_initials_and_no_generated_identity(self):
        self.assertEqual(assets.initials("Míra Reed"), "MR")
        self.assertEqual(assets.initials("Neri"), "N")
        self.assertEqual(assets.initials(""), "?")
        with self.assertRaises(DataError):
            assets.validate_entry(dict(entry(), person_id="Player name"))


if __name__ == "__main__":
    unittest.main()
