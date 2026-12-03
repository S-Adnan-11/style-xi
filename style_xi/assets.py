"""Operator-only raster acquisition and offline, digest-bound portrait serving."""

from copy import deepcopy
from datetime import datetime
import hashlib
import http.client
import io
import ipaddress
import math
import os
from pathlib import Path
import re
import socket
import ssl
import tempfile
import time
from urllib.parse import urljoin, urlsplit
import warnings

from PIL import Image, UnidentifiedImageError

from .storage import DataError, canonical

MAX_ASSET_BYTES = 2 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_PIXELS = 4_000_000
MAX_DIMENSION = 4096
MAX_REDIRECTS = 2
TIMEOUT = 15
TOTAL_TIMEOUT = 30
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
ENTRY_KEYS = {
    "asset_id", "person_id", "source_url", "source_page", "creator", "licence",
    "licence_url", "attribution", "retrieved_at", "sha256", "file_name", "width",
    "height", "format", "status", "export_allowed", "portrait_date",
}
_DIGEST = re.compile(r"[a-f0-9]{64}\Z")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}\Z")


def _text(value, maximum=2000):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value)):
        raise DataError("portrait_invalid_metadata")
    return value


def _https(url):
    _text(url, 2048)
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if (parsed.scheme != "https" or not host or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 443)
                or parsed.fragment or "\\" in url or "%" in parsed.netloc
                or host.endswith(".")):
            raise ValueError()
        host = host.encode("idna").decode("ascii").lower()
    except (ValueError, UnicodeError):
        raise DataError("portrait_https_url_required") from None
    return parsed, host


def validate_entry(entry):
    """Validate provenance shape. This alone is not an approval decision."""
    if (not isinstance(entry, dict)
            or set(entry) not in (ENTRY_KEYS, ENTRY_KEYS | {"display_crop"})):
        raise DataError("portrait_invalid_entry_schema")
    for key in ("asset_id", "person_id"):
        if not isinstance(entry[key], str) or not _SAFE_ID.fullmatch(entry[key]):
            raise DataError("portrait_invalid_identity")
    if ":" not in entry["person_id"]:
        raise DataError("portrait_source_qualified_person_required")
    for key in ("creator", "licence", "attribution"):
        _text(entry[key])
    for key in ("source_url", "source_page", "licence_url"):
        _https(entry[key])
    try:
        timestamp = datetime.fromisoformat(entry["retrieved_at"].replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError()
        if entry["portrait_date"] is not None:
            _text(entry["portrait_date"], 80)
    except (TypeError, ValueError, AttributeError):
        raise DataError("portrait_invalid_timestamp") from None
    if (not isinstance(entry["sha256"], str) or not _DIGEST.fullmatch(entry["sha256"])
            or entry["file_name"] != entry["sha256"] + ".raster"
            or type(entry["width"]) is not int or type(entry["height"]) is not int
            or not 1 <= entry["width"] <= MAX_DIMENSION
            or not 1 <= entry["height"] <= MAX_DIMENSION
            or entry["width"] * entry["height"] > MAX_PIXELS
            or entry["format"] not in FORMATS
            or entry["status"] not in ("approved", "revoked")
            or type(entry["export_allowed"]) is not bool):
        raise DataError("portrait_invalid_raster_metadata")
    if "display_crop" in entry:
        crop = entry["display_crop"]
        if (not isinstance(crop, dict) or set(crop) != {"x", "y", "width", "height"}
                or any(type(value) not in (int, float) or not math.isfinite(value)
                       for value in crop.values())
                or not 0 <= crop["x"] <= 1 or not 0 <= crop["y"] <= 1
                or not .1 <= crop["width"] <= 1 or not .1 <= crop["height"] <= 1
                or crop["x"] + crop["width"] > 1 or crop["y"] + crop["height"] > 1):
            raise DataError("portrait_invalid_display_crop")
    return deepcopy(entry)


def validate_manifest(manifest, *, expected_sha256=None):
    if (not isinstance(manifest, dict) or set(manifest) != {"schema_version", "kind", "assets"}
            or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
            or manifest["kind"] != "style_xi_portraits" or not isinstance(manifest["assets"], list)
            or len(manifest["assets"]) > 20000):
        raise DataError("portrait_unsupported_manifest")
    ids, people = set(), set()
    for entry in manifest["assets"]:
        validate_entry(entry)
        if entry["asset_id"] in ids or entry["person_id"] in people:
            raise DataError("portrait_duplicate_identity")
        ids.add(entry["asset_id"])
        people.add(entry["person_id"])
    try:
        raw = canonical(manifest)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise DataError("portrait_invalid_manifest_json") from None
    if len(raw) > MAX_MANIFEST_BYTES:
        raise DataError("portrait_manifest_size_limit")
    if expected_sha256 is not None and (
            not isinstance(expected_sha256, str) or not _DIGEST.fullmatch(expected_sha256)
            or hashlib.sha256(raw).hexdigest() != expected_sha256):
        raise DataError("portrait_manifest_digest_mismatch")
    return deepcopy(manifest)


def _contained(root, file_name):
    root = Path(root)
    try:
        resolved_root = root.resolve(strict=True)
        if not resolved_root.is_dir() or root.is_symlink():
            raise ValueError()
        candidate = root / file_name
        if (Path(file_name).name != file_name or ":" in file_name or "\\" in file_name
                or "/" in file_name or candidate.is_symlink()
                or candidate.resolve().parent != resolved_root):
            raise ValueError()
        return candidate
    except (OSError, ValueError, RuntimeError):
        raise DataError("portrait_path_outside_asset_root") from None


def validate_raster(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_ASSET_BYTES:
        raise DataError("portrait_size_limit")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
                format_name = image.format
                if (format_name not in FORMATS or not 1 <= width <= MAX_DIMENSION
                        or not 1 <= height <= MAX_DIMENSION or width * height > MAX_PIXELS
                        or getattr(image, "n_frames", 1) != 1):
                    raise DataError("portrait_unsupported_raster")
                image.verify()
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
        return {"width": width, "height": height, "format": format_name}
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        raise DataError("portrait_invalid_raster") from None


def _addresses(host):
    try:
        # Literal IPs and every private/reserved DNS answer are rejected.
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise DataError("portrait_ip_host_forbidden")
        addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise DataError("portrait_nonpublic_host")
        return addresses
    except (OSError, ValueError):
        raise DataError("portrait_dns_unavailable") from None


def _remaining_timeout(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DataError("portrait_download_timeout")
    return min(TIMEOUT, remaining)


class _DeadlineReader(io.RawIOBase):
    """Apply the absolute budget to every socket read, including header lines."""

    def __init__(self, stream, sock, deadline):
        self.stream, self.sock, self.deadline = stream, sock, deadline

    def readable(self):
        return True

    def readinto(self, buffer):
        self.sock.settimeout(_remaining_timeout(self.deadline))
        return self.stream.readinto(buffer)

    def close(self):
        try:
            self.stream.close()
        finally:
            super().close()


class _DeadlineSocket:
    def __init__(self, sock, deadline):
        self.sock, self.deadline = sock, deadline

    def __getattr__(self, name):
        return getattr(self.sock, name)

    def makefile(self, mode):
        if mode != "rb":
            raise DataError("portrait_invalid_transport_mode")
        # SocketIO retains its reference even when HTTP closes the connection
        # after response headers. Closing the reader releases that reference.
        stream = self.sock.makefile(mode, buffering=0)
        return io.BufferedReader(_DeadlineReader(stream, self.sock, self.deadline))

    def sendall(self, data):
        self.sock.settimeout(_remaining_timeout(self.deadline))
        return self.sock.sendall(data)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, address, timeout, deadline=None):
        super().__init__(host, timeout=timeout, context=ssl.create_default_context())
        self.address = address
        self.deadline = time.monotonic() + timeout if deadline is None else deadline

    def connect(self):
        # Connect to the checked address, retaining TLS certificate and SNI checks.
        sock = socket.create_connection((self.address, 443), self.timeout)
        try:
            sock.settimeout(_remaining_timeout(self.deadline))
            secure = self._context.wrap_socket(sock, server_hostname=self.host)
            self.sock = _DeadlineSocket(secure, self.deadline)
        except BaseException:
            sock.close()
            raise


def download_portrait(url, allowed_hosts):
    """Fetch one allowlisted raster. No proxies, cookies or automatic redirects."""
    if not isinstance(allowed_hosts, (set, frozenset, list, tuple)) or not allowed_hosts:
        raise DataError("portrait_host_allowlist_required")
    allowed = {str(host).lower() for host in allowed_hosts}
    deadline = time.monotonic() + TOTAL_TIMEOUT
    current = url
    for redirect in range(MAX_REDIRECTS + 1):
        parsed, host = _https(current)
        if host not in allowed or parsed.query:
            raise DataError("portrait_host_or_tracking_url_forbidden")
        address = _addresses(host)[0]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DataError("portrait_download_timeout")
        connection = _PinnedHTTPSConnection(host, address, min(TIMEOUT, remaining), deadline)
        try:
            connection.request("GET", parsed.path or "/", headers={
                "Accept": "image/png,image/jpeg,image/webp", "User-Agent": "Style-XI/1.0 portrait-cache"})
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location or redirect == MAX_REDIRECTS:
                    raise DataError("portrait_redirect_limit")
                current = urljoin(current, location)
                continue
            if response.status != 200:
                raise DataError("portrait_http_failure")
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type not in FORMATS.values():
                raise DataError("portrait_invalid_content_type")
            length = response.getheader("Content-Length")
            if length is not None and (not length.isdecimal() or int(length) > MAX_ASSET_BYTES):
                raise DataError("portrait_size_limit")
            chunks, total = [], 0
            while True:
                if time.monotonic() >= deadline:
                    raise DataError("portrait_download_timeout")
                chunk = response.read(min(65536, MAX_ASSET_BYTES + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > MAX_ASSET_BYTES:
                    raise DataError("portrait_size_limit")
            raw = b"".join(chunks)
            metadata = validate_raster(raw)
            if FORMATS[metadata["format"]] != content_type:
                raise DataError("portrait_content_type_mismatch")
            return raw
        except (OSError, http.client.HTTPException):
            raise DataError("portrait_download_unavailable") from None
        finally:
            connection.close()
    raise DataError("portrait_redirect_limit")


def store_portrait(root, entry, raw):
    """Store reviewed bytes by digest without overwriting an existing asset."""
    entry = validate_entry(entry)
    if entry["status"] != "approved":
        raise DataError("portrait_not_approved")
    metadata = validate_raster(raw)
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise DataError("portrait_digest_mismatch")
    if metadata != {key: entry[key] for key in ("width", "height", "format")}:
        raise DataError("portrait_raster_metadata_mismatch")
    target = _contained(root, entry["file_name"])
    if target.exists():
        if target.stat().st_size > MAX_ASSET_BYTES or target.read_bytes() != raw:
            raise DataError("portrait_existing_asset_conflict")
        return entry
    fd, temporary = tempfile.mkstemp(prefix="portrait-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link publishes complete bytes and fails if another writer won.
        try:
            os.link(temporary, target)
        except FileExistsError:
            if target.is_symlink() or target.read_bytes() != raw:
                raise DataError("portrait_existing_asset_conflict") from None
    finally:
        os.unlink(temporary)
    return entry


def cache_portrait(root, entry, allowed_hosts):
    entry = validate_entry(entry)
    if entry["status"] != "approved":
        raise DataError("portrait_not_approved")
    return store_portrait(root, entry, download_portrait(entry["source_url"], allowed_hosts))


def load_portrait(root, entry, person_id, *, revoked=()):
    """Read an operator-approved entry; invalid or revoked assets use UI fallback."""
    try:
        entry = validate_entry(entry)
        if entry["person_id"] != person_id or entry["status"] != "approved" or entry["asset_id"] in revoked:
            return None
        path = _contained(root, entry["file_name"])
        if path.stat().st_size > MAX_ASSET_BYTES:
            return None
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            return None
        if validate_raster(raw) != {key: entry[key] for key in ("width", "height", "format")}:
            return None
        return raw
    except (DataError, OSError):
        return None


def initials(name):
    words = [word for word in str(name).split() if word]
    return "".join(word[0].upper() for word in (words[:1] if len(words) < 2 else (words[0], words[-1]))) or "?"
