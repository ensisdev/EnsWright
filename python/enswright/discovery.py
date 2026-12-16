"""Bounded, non-executing JAR inspection. Descriptors are hints, not full coverage."""
from pathlib import Path
import hashlib
import re
import zipfile
from .errors import LabError


def inspect_jar(path):
    path = Path(path).resolve()
    if path.stat().st_size > 256 * 1024 * 1024:
        raise LabError("JAR_TOO_LARGE", "Inspection limit is 256 MiB")
    with zipfile.ZipFile(path) as jar:
        infos = jar.infolist()
        if len(infos) > 100_000:
            raise LabError("JAR_TOO_LARGE", "Too many JAR entries")
        names = {entry.filename for entry in infos}
        descriptors = {}
        for name in ("plugin.yml", "paper-plugin.yml", "fabric.mod.json"):
            if name in names:
                entry = jar.getinfo(name)
                if entry.file_size > 1024 * 1024:
                    raise LabError("DESCRIPTOR_TOO_LARGE", name)
                descriptors[name] = jar.read(entry).decode("utf-8", errors="replace")
        class_majors = []
        for entry in infos:
            if entry.filename.endswith(".class") and not entry.filename.startswith("META-INF/versions/"):
                with jar.open(entry) as stream: header = stream.read(8)
                if len(header) == 8 and header[:4] == b"\xca\xfe\xba\xbe": class_majors.append(int.from_bytes(header[6:8], "big"))
                if len(class_majors) >= 256: break
        classes = sorted(n[:-6].replace("/", ".") for n in names if n.endswith(".class"))
        hint = "\n".join(descriptors.values())
        def field(key):
            match = re.search(r"(?m)^" + re.escape(key) + r":\s*([^\n#]+)", hint)
            return match.group(1).strip().strip("\"'") if match else None
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return {"path": str(path), "sha256": digest,
                "name_hint": field("name"), "main_hint": field("main"),
                "api_version_hint": field("api-version"), "folia_supported_hint": field("folia-supported"),
                "base_class_major_hint": max(class_majors, default=None),
                "descriptors": descriptors, "classes": classes, "class_count": len(classes),
                "resources": sorted(n for n in names if not n.endswith((".class", "/")))[:2000],
                "discovery": "static; runtime registrations require loading; no decompilation performed"}
