"""On-demand remote client assets (bridge JAR + Fabric API) for published installs.

Wheel installs do not bundle the client bridge JAR or the third-party Fabric
API JAR: both are Minecraft-version specific binaries fetched into the user
cache (``<cache>/assets-remote/<mc>/``) and verified by SHA-256.  Downloads go
through :func:`enswright.provision.fetch`; expected digests come from a
``<url>.sha256`` sidecar when one is published (Fabric Maven always provides
one) and are otherwise recorded in a local ``<jar>.sha256`` marker after a
verified download, mirroring ``provision.fabric_api_jar``.

Decision (Faz 6): missing assets are *reported*, not raised.  ``ensure_assets``
and ``asset_status`` return plain dicts whose top-level ``status`` is one of
``ready`` / ``missing`` / ``invalid`` / ``checksum_failed`` / ``error`` so
callers such as ``diagnostics.doctor`` can surface them without try/except.
Only an unsupported Minecraft version (a programming error, like
``provision.fabric_api_jar``) raises ``ValueError``.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import provision as _provision
from .provision import BRIDGE_PATTERN, FABRIC_API_MAVEN, FABRIC_API_RELEASES, sha256_file

# Re-exported through the module so tests can patch ``enswright.provision.fetch``
# (the real download path) instead of a copy imported here.
fetch = _provision.fetch

GITHUB_RELEASE_BASE = "https://github.com/ensisdev/EnsWright/releases/download"

# Per-Minecraft-version source definitions.  ``release`` is the EnsWright
# release tag (without the leading ``v``) that carries the bridge asset; it
# must be bumped in lock-step with pyproject/BEGIN release version when a new
# GitHub release is published (see docs/PUBLISHING.md, Faz 6).
ASSET_MANIFEST = {
    "1.21.4": {
        "bridge": {
            "filename": BRIDGE_PATTERN.format(version="1.21.4"),
            "release": "1.0.0",
            "url": (
                f"{GITHUB_RELEASE_BASE}/v1.0.0/"
                + BRIDGE_PATTERN.format(version="1.21.4")
            ),
        },
        "fabric_api": {
            "release": FABRIC_API_RELEASES["1.21.4"],
            "filename": f"fabric-api-{FABRIC_API_RELEASES['1.21.4']}.jar",
            "url": (
                f"{FABRIC_API_MAVEN}{FABRIC_API_RELEASES['1.21.4']}"
                f"/fabric-api-{FABRIC_API_RELEASES['1.21.4']}.jar"
            ),
        },
    },
}


def _entry(version):
    try:
        return ASSET_MANIFEST[version]
    except KeyError:
        raise ValueError(f"No remote asset manifest for Minecraft {version}") from None


def asset_dir(cache, version="1.21.4"):
    """Cache directory holding the remote assets for one Minecraft version."""
    _entry(version)
    return Path(cache).resolve() / "assets-remote" / str(version)


def _remote_digest(url):
    """Expected SHA-256 from the ``<url>.sha256`` sidecar, or ``None``."""
    return _provision._remote_sha256(url)


def _marker_digest(path):
    marker = path.with_suffix(path.suffix + ".sha256")
    if not marker.is_file():
        return None
    recorded = marker.read_text(encoding="ascii", errors="replace").strip().lower()
    return recorded if re.fullmatch(r"[0-9a-f]{64}", recorded) else None


def _write_marker(path, digest):
    marker = path.with_suffix(path.suffix + ".sha256")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(digest + "\n", encoding="ascii")
    return marker


def _status_of(path):
    """Offline state of one cached file: cached / unverified / invalid / missing."""
    if not path.is_file():
        return "missing", None, False
    actual = sha256_file(path)
    recorded = _marker_digest(path)
    if recorded is None:
        return "unverified", actual, False
    if recorded == actual:
        return "cached", actual, True
    return "invalid", actual, False


def asset_status(cache, version="1.21.4"):
    """Report cached remote assets without any network access."""
    manifest = _entry(version)
    directory = asset_dir(cache, version)
    assets = {}
    for key in ("bridge", "fabric_api"):
        spec = manifest[key]
        path = directory / spec["filename"]
        state, digest, verified = _status_of(path)
        assets[key] = {
            "path": str(path),
            "url": spec["url"],
            "exists": path.is_file(),
            "state": state,
            "sha256": digest,
            "cached": verified,
            "verified": verified,
            "downloaded": False,
        }
    if all(a["verified"] for a in assets.values()):
        overall = "ready"
    elif any(a["state"] == "invalid" for a in assets.values()):
        overall = "invalid"
    elif any(a["state"] == "missing" for a in assets.values()):
        overall = "missing"
    else:
        overall = "unverified"
    return {
        "version": str(version),
        "cache": str(Path(cache).resolve()),
        "assets_dir": str(directory),
        "status": overall,
        "bridge": assets["bridge"],
        "fabric_api": assets["fabric_api"],
    }


def _ensure_one(key, spec, directory, explicit, download):
    path = Path(explicit).resolve() if explicit is not None else directory / spec["filename"]
    result = {
        "path": str(path),
        "url": spec["url"],
        "sha256": None,
        "state": "missing",
        "cached": False,
        "downloaded": False,
        "verified": False,
        "error": None,
    }
    if explicit is not None:
        if path.is_file():
            result.update(state="provided", sha256=sha256_file(path), verified=True)
        else:
            result["error"] = f"Explicit {key} JAR not found: {path}"
        return result

    state, digest, verified = _status_of(path)
    if verified:
        result.update(state="cached", sha256=digest, cached=True, verified=True)
        return result
    if state == "unverified":
        # Local file with no marker: accept it and (re)create the local
        # marker below; no network needed, and no digest is claimed for it.
        _write_marker(path, digest)
        result.update(state="cached", sha256=digest, cached=True, verified=False)
        return result
    if not download:
        result["state"] = state  # "missing" or "invalid"
        if state == "invalid":
            result["sha256"] = digest
            result["error"] = f"{path.name} does not match its .sha256 marker"
        else:
            result["error"] = f"{path.name} not in cache ({path}); run with download=True"
        return result

    try:
        expected = _remote_digest(spec["url"])
        if state == "invalid":
            # provision.fetch short-circuits a digest-less existing file.
            path.unlink(missing_ok=True)
        _provision.fetch(spec["url"], path, expected)
        actual = sha256_file(path)
        if expected and actual != expected:
            path.unlink(missing_ok=True)
            result.update(state="checksum_failed", sha256=actual,
                          error=f"{path.name} SHA-256 {actual} != expected {expected}")
            return result
        _write_marker(path, actual)
        result.update(state="downloaded", sha256=actual, downloaded=True, verified=True)
        return result
    except Exception as exc:  # reportable, doctor-friendly (see module docstring)
        code = getattr(exc, "code", None) or type(exc).__name__
        result.update(state="checksum_failed" if code == "CHECKSUM_FAILED" else "error",
                      error=f"{code}: {exc}")
        return result


def ensure_assets(cache, version="1.21.4", *, bridge_jar=None, fabric_api=None,
                  download=True, timeout=90):
    """Make the bridge and Fabric API JARs available under ``<cache>/assets-remote/<mc>/``.

    ``timeout`` is accepted for call-site compatibility; downloads go through
    ``provision.fetch``, which enforces its own retry/timeout policy.

    Returns ``{"bridge": {...}, "fabric_api": {...}, "status": ...}`` where
    each asset carries ``path``/``sha256``/``state`` (``cached`` | ``downloaded``
    | ``provided`` | ``missing`` | ``invalid`` | ``checksum_failed`` | ``error``)
    plus ``cached``/``downloaded`` booleans.  Missing assets with
    ``download=False`` yield ``status="missing"`` instead of raising.
    """
    manifest = _entry(version)
    directory = asset_dir(cache, version)
    directory.mkdir(parents=True, exist_ok=True)
    bridge = _ensure_one("bridge", manifest["bridge"], directory, bridge_jar, download)
    fabric = _ensure_one("fabric_api", manifest["fabric_api"], directory, fabric_api, download)
    states = {bridge["state"], fabric["state"]}
    if states <= {"cached", "downloaded", "provided"}:
        overall = "ready"
    elif "checksum_failed" in states:
        overall = "checksum_failed"
    elif "invalid" in states:
        overall = "invalid"
    elif "missing" in states:
        overall = "missing"
    else:
        overall = "error"
    return {
        "version": str(version),
        "cache": str(Path(cache).resolve()),
        "assets_dir": str(directory),
        "status": overall,
        "bridge": bridge,
        "fabric_api": fabric,
    }
