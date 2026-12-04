# Approved player portraits

Portrait acquisition belongs in operator tools. The app reads local cached
rasters and uses initials when an image is missing, invalid or revoked. It never
fetches a player-supplied URL. A generated face must never represent a real player.

The portrait manifest is a JSON object with `schema_version: 1`,
`kind: "style_xi_portraits"` and an `assets` list. Every entry requires:

- `asset_id` and a source-qualified `person_id`, matching a verified player identity;
- `source_url`, `source_page`, `creator`, `licence`, `licence_url` and `attribution`;
- a timezone-aware `retrieved_at`, optional `portrait_date`, and `export_allowed`;
- `sha256`, `file_name`, `width`, `height`, `format` and `status`.

An optional `display_crop` contains normalized `x`, `y`, `width` and `height` for
a presentation viewport. Values are finite, the rectangle stays inside the raster,
and width/height must each be at least 0.1. This lets the interface focus on a
recognizable portrait without rewriting approved image bytes or changing their
digest. Preserve the source credit and disclose a display crop when used.

`status` is `approved` or `revoked`. The filename is the SHA-256 digest followed
by `.raster`. Supported formats are PNG, JPEG and WebP. The manifest's approval
label is descriptive: the operator must separately trust its expected digest.
`validate_manifest(value, expected_sha256=trusted_digest)` checks the canonical
JSON digest as well as schema and identity uniqueness. Never take that expected
digest from the same untrusted file.

Before retrieval, inspect the source's actual component rights and preserve the
required credit. Statistics permission does not establish portrait permission.
Record an archival date only when the source supports it. An undated photograph
does not become a historical image because a historical season is selected.

`download_portrait(url, allowed_hosts)` accepts only HTTPS on port 443 and exact
operator-allowlisted hosts. It rejects credentials, tracking queries, private or
reserved DNS answers and literal IP hosts. Connections use the checked IP with
normal TLS certificate/SNI verification, preventing a second DNS lookup from
redirecting the socket. Redirects are checked individually and limited to two.
There are no automatic retries, cookies, proxies or app-runtime requests.

Downloads are limited to 2 MiB. A shared absolute deadline bounds TLS, header and
body reads across redirects; each underlying read receives only the remaining
budget, so a peer cannot restart the timeout by dripping bytes. A decoded
single-frame raster must fit 4 million pixels and 4,096 pixels on either side.
SVG, HTML, animation, malformed images and content-type mismatches are rejected.
`validate_raster(bytes)` reports the actual format and dimensions; the manifest
must match them and the content digest exactly.

After rights review and manifest construction, `store_portrait(root, entry, bytes)`
publishes complete bytes without overwriting an existing file.
`cache_portrait(root, entry, allowed_hosts)` combines retrieval and storage when
the expected digest is already known. The operator creates the asset directory.
Files stay under that directory; traversal, alternate streams and symlink targets
are rejected.

`load_portrait(root, entry, person_id, revoked=())` verifies identity, status,
revocation, size, digest and decoded metadata on each read. It returns bytes or
`None` for the designed fallback. Call it only with an operator-trusted manifest.
Exports must preserve required attribution and omit images whose rights do not
allow export. Real assets remain outside the source repository unless separately
cleared for distribution.
