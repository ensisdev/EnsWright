"""Pinned Fabric client versions for the EnsWright client bridge.

Single source of truth for the Minecraft / Fabric Loader / Yarn /
Fabric API / tiny-remapper pins used to build (and provision) the
client bridge.  ``provision.FABRIC_API_RELEASES`` / ``BRIDGE_PATTERN``
still hold the 1.21.4 values for the existing runtime path; the
1.21.4 row here must stay consistent with them (see
tests/test_client_versions.py).

Version data (Fabric meta, queried 2026-12):

- 1.21.4: loader 0.20.1 (the previous hard-coded pin 0.16.10 also
  worked; 0.20.1 is the current Fabric meta release),
  yarn 1.21.4+build.8, fabric-api 0.119.3+1.21.4 (0.119.4 also
  exists; 0.119.3 stays pinned), tiny-remapper 0.10.4.
- 1.20.4: loader 0.20.1, yarn 1.20.4+build.3,
  fabric-api 0.97.3+1.20.4.
- 1.21.8: loader 0.20.1, yarn 1.21.8+build.1,
  fabric-api 0.136.1+1.21.8.

tiny-remapper 0.10.4 is verified for 1.21.4; the same pin is assumed
for the other rows and is marked as unverified in ``notes``.
Only 1.21.4 is ``supported`` (built/proven); the other rows are
``experimental`` until a bridge build/run is verified for them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .errors import LabError

DEFAULT_CLIENT_VERSION = "1.21.4"
DEFAULT_VERSION = DEFAULT_CLIENT_VERSION
BRIDGE_JAR_PATTERN = "EnsWright-ClientBridge-{version}.jar"

ClientStatus = Literal["supported", "experimental"]


@dataclass(frozen=True)
class ClientVersion:
    minecraft_version: str
    loader: str
    yarn: str
    fabric_api: str
    tiny_remapper: str
    bridge_jar: str = BRIDGE_JAR_PATTERN
    status: ClientStatus = "experimental"
    notes: str = ""

    def __post_init__(self):
        for field in ("minecraft_version", "loader", "yarn", "fabric_api", "tiny_remapper", "bridge_jar"):
            if not str(getattr(self, field) or "").strip():
                raise ValueError(f"ClientVersion.{field} must not be empty for {self.minecraft_version!r}")
        if self.status not in ("supported", "experimental"):
            raise ValueError(f"ClientVersion.status must be 'supported' or 'experimental', got {self.status!r}")
        if not self.fabric_api.endswith("+" + self.minecraft_version):
            raise ValueError(
                f"fabric_api {self.fabric_api!r} must end with '+{self.minecraft_version}'")
        if not self.yarn.startswith(self.minecraft_version + "+build."):
            raise ValueError(
                f"yarn {self.yarn!r} must start with '{self.minecraft_version}+build.'")
        if "{version}" not in self.bridge_jar:
            raise ValueError("bridge_jar must be a name pattern containing '{version}'")

    @property
    def version(self) -> str:
        return self.minecraft_version

    def bridge_jar_name(self, version: str | None = None) -> str:
        return self.bridge_jar.format(version=version or self.minecraft_version)

    def as_dict(self) -> dict:
        return {
            "minecraft_version": self.minecraft_version,
            "loader": self.loader,
            "yarn": self.yarn,
            "fabric_api": self.fabric_api,
            "tiny_remapper": self.tiny_remapper,
            "bridge_jar": self.bridge_jar,
            "status": self.status,
            "notes": self.notes,
        }


CLIENT_VERSIONS: dict[str, ClientVersion] = {
    "1.20.4": ClientVersion(
        minecraft_version="1.20.4",
        loader="0.20.1",
        yarn="1.20.4+build.3",
        fabric_api="0.97.3+1.20.4",
        tiny_remapper="0.10.4",
        status="experimental",
        notes="tiny-remapper 0.10.4 assumed (verified only for 1.21.4); not yet built/run",
    ),
    "1.21.4": ClientVersion(
        minecraft_version="1.21.4",
        loader="0.20.1",
        yarn="1.21.4+build.8",
        fabric_api="0.119.3+1.21.4",
        tiny_remapper="0.10.4",
        status="supported",
        notes="loader 0.20.1 per Fabric meta (previous pin 0.16.10 also worked); "
              "fabric-api pinned at 0.119.3 (0.119.4 also available)",
    ),
    "1.21.8": ClientVersion(
        minecraft_version="1.21.8",
        loader="0.20.1",
        yarn="1.21.8+build.1",
        fabric_api="0.136.1+1.21.8",
        tiny_remapper="0.10.4",
        status="experimental",
        notes="tiny-remapper 0.10.4 assumed (verified only for 1.21.4); not yet built/run",
    ),
}


def supported_versions(status: str | None = None) -> tuple[str, ...]:
    """All client versions in the table, in table order.

    Experimental rows are included (``get_client_version`` accepts
    them); pass ``status="supported"`` for only proven versions.
    """
    return tuple(
        version for version, row in CLIENT_VERSIONS.items()
        if status is None or row.status == status
    )


def get_client_version(version: str | None = None) -> ClientVersion:
    """Return the pinned row for ``version`` (default: 1.21.4).

    Raises ``LabError`` with code ``CLIENT_VERSION_UNSUPPORTED``
    listing every known version when ``version`` is not in the table.
    """
    requested = DEFAULT_CLIENT_VERSION if version is None else str(version).strip()
    row = CLIENT_VERSIONS.get(requested)
    if row is None:
        known = ", ".join(supported_versions())
        raise LabError(
            "CLIENT_VERSION_UNSUPPORTED",
            f"Unsupported Minecraft client version {requested!r}. "
            f"Supported client versions: {known} (default: {DEFAULT_CLIENT_VERSION})",
            details={"requested": requested, "supported": list(supported_versions()),
                     "default": DEFAULT_CLIENT_VERSION},
        )
    return row


__all__ = [
    "BRIDGE_JAR_PATTERN",
    "CLIENT_VERSIONS",
    "ClientVersion",
    "DEFAULT_CLIENT_VERSION",
    "DEFAULT_VERSION",
    "get_client_version",
    "supported_versions",
]
