"""Portable evidence archives with explicit size limits and no game binaries."""
from pathlib import Path
import zipfile

EXTENSIONS = {".json", ".jsonl", ".html", ".png", ".sparkprofile", ".jfr", ".log", ".txt"}


def bundle(session, output, max_bytes=128 * 1024 * 1024):
    session.report()
    output = Path(output).resolve()
    if output.is_relative_to(session.directory.resolve()): raise ValueError("Bundle must be outside session directory")
    selected, skipped, total = [], [], 0
    for file in sorted(session.directory.rglob("*")):
        relative = file.relative_to(session.directory)
        if not file.is_file() or file.is_symlink(): continue
        if len(relative.parts) > 1 and not relative.parts[0].startswith("client-") and file.suffix != ".sparkprofile" and file.name != "shutdown-report.json": continue
        if file.suffix not in EXTENSIONS or any(part in ("world", "world_nether", "world_the_end", "libraries", "versions", "cache", "config") for part in relative.parts): continue
        size = file.stat().st_size
        if total + size > max_bytes:
            skipped.append(str(relative)); continue
        selected.append(file); total += size
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in selected: archive.write(file, file.relative_to(session.directory))
    return {"path": str(output), "files": len(selected), "uncompressed_bytes": total, "skipped": skipped,
            "limits": ["Logs and plugin outputs may contain sensitive data; inspect before sharing", "Game JARs and world/config directories excluded"]}
