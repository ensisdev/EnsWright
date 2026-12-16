"""BlockDisplay animation engine & real in-game Minecraft texture extractor for Three.js Studio."""
from __future__ import annotations
import json
from pathlib import Path
import re
import struct
import zipfile
import zlib
from .fastboot import default_cache
from .preview3d import color_for_material, load_scene
from .provision import fetch
from .telemetry_bus import StudioBus

_TEX_CACHE: dict[str, bytes] = {}
_JAR_CACHE: dict[str, Path] = {}


def normalize_material_name(material: str | None) -> str:
    short = str(material or "stone").lower().strip()
    if ":" in short:
        short = short.split(":", 1)[1]
    short = short.split("[", 1)[0].strip()
    return re.sub(r"[^a-z0-9_]+", "", short) or "stone"


def ensure_client_jar(cache: str | Path | None = None, version: str = "1.21.4") -> Path | None:
    """Locate or download Mojang's official client JAR (checksum-verified) for real game textures."""
    c = default_cache(cache)
    direct = c / f"minecraft-{version}.jar"
    if direct.is_file() and zipfile.is_zipfile(direct):
        return direct
    for cand in sorted(c.glob("minecraft-*.jar"), reverse=True):
        if zipfile.is_zipfile(cand):
            return cand
    meta_file = c / "metadata" / f"{version}.json"
    if meta_file.is_file():
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        dl = meta.get("downloads", {}).get("client")
        if dl and dl.get("url"):
            return fetch(dl["url"], direct, dl.get("sha1"), "sha1")
    return None


def _procedural_pixel_png(rgb: tuple[int, int, int], seed_name: str, size: int = 16) -> bytes:
    """Generate a crisp 16x16 Minecraft-style textured PNG when offline or texture is missing."""
    h = sum((i + 1) * ord(ch) for i, ch in enumerate(seed_name))
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            edge = x in (0, size - 1) or y in (0, size - 1)
            n = ((x * 37 + y * 91 + h) % 23) - 11
            delta = (-14 if edge else 0) + n
            raw.extend((
                max(0, min(255, rgb[0] + delta)),
                max(0, min(255, rgb[1] + delta)),
                max(0, min(255, rgb[2] + delta)),
            ))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def get_mc_texture_png(material: str, cache: str | Path | None = None) -> bytes:
    """Return real 16x16 Minecraft texture PNG bytes from cached Mojang client JAR (or crisp fallback)."""
    name = normalize_material_name(material)
    if name in _TEX_CACHE:
        return _TEX_CACHE[name]

    c = default_cache(cache)
    jars = sorted(c.glob("minecraft-*.jar"), reverse=True)
    candidates = (
        f"assets/minecraft/textures/block/{name}.png",
        f"assets/minecraft/textures/block/{name}_side.png",
        f"assets/minecraft/textures/block/{name}_top.png",
        f"assets/minecraft/textures/block/{name}_front.png",
        f"assets/minecraft/textures/block/{name}s.png",
        f"assets/minecraft/textures/item/{name}.png",
    )
    for jar_path in jars:
        try:
            with zipfile.ZipFile(jar_path) as z:
                names_set = set(z.namelist())
                for rel in candidates:
                    if rel in names_set:
                        data = z.read(rel)
                        _TEX_CACHE[name] = data
                        return data
        except (OSError, zipfile.BadZipFile):
            continue

    fallback = _procedural_pixel_png(color_for_material(name), name)
    _TEX_CACHE[name] = fallback
    return fallback


class BlockDisplayAnimationRecorder:
    """Capture live world.displays snapshots into interpolated Three.js keyframe tracks."""

    def __init__(self):
        self.frames: list[dict] = []
        self.tracks: dict[str, list[dict]] = {}

    def record_tick(self, displays: list[dict], *, t_ms: float, label: str = "") -> dict:
        scene = load_scene(displays, title=label or f"t={int(t_ms)}ms")
        parts = scene.get("parts", [])
        idx = len(self.frames)
        frame = {
            "index": idx,
            "t_ms": round(float(t_ms), 1),
            "label": label or f"Kare {idx + 1}",
            "live_displays": len(displays),
            "parts": parts,
        }
        self.frames.append(frame)
        for p in parts:
            pid = str(p.get("id", f"part-{idx}"))
            self.tracks.setdefault(pid, []).append({
                "t_ms": frame["t_ms"],
                "pos": p.get("pos", [0, 0, 0]),
                "scale": p.get("scale", [1, 1, 1]),
                "quat": p.get("quat", [0, 0, 0, 1]),
                "euler": p.get("euler", [0, 0, 0]),
                "material": p.get("material"),
                "color": p.get("color"),
            })
        return frame

    def export(
        self,
        title: str,
        *,
        studio_root: str | Path = ".enswright",
        scene_id: str | None = None,
    ) -> dict:
        duration_ms = self.frames[-1]["t_ms"] if self.frames else 0.0
        parts = self.frames[0]["parts"] if self.frames else []
        payload = {
            "schema": "enswright.bd-anim/v1",
            "title": title,
            "duration_ms": duration_ms,
            "parts": parts,
            "frames": self.frames,
            "tracks": self.tracks,
            "analysis": {
                "part_count": max((len(f["parts"]) for f in self.frames), default=0),
                "frame_count": len(self.frames),
                "track_count": len(self.tracks),
                "anomalies": [],
            },
        }
        return StudioBus(studio_root).save_scene3d(scene_id, payload)
