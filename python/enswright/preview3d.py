"""3D Model & Block Display previewer, structural geometry analyzer, software PNG renderer, and interactive HTML viewer."""
from __future__ import annotations
import json
import math
from pathlib import Path
import re
import struct
import time
import uuid
import zlib
from .telemetry_bus import StudioBus

BLOCK_COLORS: dict[str, tuple[int, int, int]] = {
    "stone": (132, 136, 140),
    "cobblestone": (118, 118, 122),
    "deepslate": (76, 78, 86),
    "oak_planks": (162, 130, 78),
    "spruce_planks": (114, 84, 48),
    "dark_oak_planks": (68, 44, 24),
    "oak_log": (108, 84, 52),
    "iron_block": (216, 218, 222),
    "gold_block": (245, 206, 62),
    "diamond_block": (98, 224, 214),
    "emerald_block": (64, 214, 110),
    "redstone_block": (196, 42, 34),
    "lapis_block": (46, 86, 178),
    "netherite_block": (66, 60, 64),
    "quartz_block": (235, 231, 223),
    "obsidian": (38, 28, 54),
    "glass": (168, 214, 232),
    "glowstone": (244, 198, 96),
    "sea_lantern": (176, 224, 214),
    "amethyst_block": (146, 98, 196),
    "copper_block": (194, 108, 78),
    "grass_block": (102, 168, 72),
    "dirt": (134, 96, 66),
    "sand": (218, 206, 160),
    "wool": (224, 224, 224),
    "concrete": (180, 184, 190),
    "black_concrete": (30, 32, 38),
    "white_concrete": (228, 232, 236),
    "red_concrete": (168, 44, 44),
    "blue_concrete": (52, 74, 168),
    "cyan_concrete": (44, 138, 156),
    "item_display": (244, 184, 84),
    "text_display": (176, 148, 244),
}


def color_for_material(name: str | None) -> tuple[int, int, int]:
    if not name:
        return (148, 163, 184)
    short = str(name).lower().replace("minecraft:", "").split("[", 1)[0].strip()
    if short in BLOCK_COLORS:
        return BLOCK_COLORS[short]
    for k, rgb in BLOCK_COLORS.items():
        if k in short:
            return rgb
    h = sum((i + 1) * ord(ch) for i, ch in enumerate(short))
    return (80 + (h * 53) % 140, 80 + (h * 97) % 140, 90 + (h * 131) % 140)


# --- Lightweight SNBT Parser ---
class _SnbtParser:
    def __init__(self, text: str):
        self.s = text
        self.n = len(text)
        self.i = 0

    def _ws(self):
        while self.i < self.n and self.s[self.i].isspace():
            self.i += 1

    def parse(self):
        self._ws()
        if self.i >= self.n:
            return None
        ch = self.s[self.i]
        if ch == "{":
            return self._obj()
        if ch == "[":
            return self._arr()
        if ch in ('"', "'"):
            return self._str()
        return self._atom()

    def _str(self) -> str:
        q = self.s[self.i]
        self.i += 1
        out = []
        while self.i < self.n:
            ch = self.s[self.i]
            self.i += 1
            if ch == "\\" and self.i < self.n:
                out.append(self.s[self.i])
                self.i += 1
            elif ch == q:
                return "".join(out)
            else:
                out.append(ch)
        return "".join(out)

    def _obj(self) -> dict:
        self.i += 1
        out = {}
        while self.i < self.n:
            self._ws()
            if self.i < self.n and self.s[self.i] == "}":
                self.i += 1
                return out
            if self.s[self.i] in ('"', "'"):
                key = self._str()
            else:
                start = self.i
                while self.i < self.n and self.s[self.i] not in ":,} \t\r\n":
                    self.i += 1
                key = self.s[start:self.i]
            self._ws()
            if self.i < self.n and self.s[self.i] == ":":
                self.i += 1
            val = self.parse()
            out[key] = val
            self._ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
        return out

    def _arr(self) -> list:
        self.i += 1
        out = []
        self._ws()
        if self.i + 1 < self.n and self.s[self.i] in ("B", "I", "L") and self.s[self.i + 1] == ";":
            self.i += 2
        while self.i < self.n:
            self._ws()
            if self.i < self.n and self.s[self.i] == "]":
                self.i += 1
                return out
            out.append(self.parse())
            self._ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
        return out

    def _atom(self):
        start = self.i
        while self.i < self.n and self.s[self.i] not in ",}] \t\r\n":
            self.i += 1
        tok = self.s[start:self.i]
        low = tok.lower()
        if low == "true":
            return True
        if low == "false":
            return False
        m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)[bBsSlLfFdD]?", tok)
        if m:
            num_s = m.group(1)
            return float(num_s) if ("." in num_s or "e" in num_s.lower() or tok[-1:].lower() in ("f", "d")) else int(num_s)
        return tok


def parse_snbt(text: str):
    return _SnbtParser(text).parse()


def _coord(tok: str) -> float:
    tok = tok.strip()
    if tok == "~" or tok == "^":
        return 0.0
    if tok.startswith(("~", "^")):
        try:
            return float(tok[1:])
        except ValueError:
            return 0.0
    try:
        return float(tok)
    except ValueError:
        return 0.0


def _quat_to_euler(q: list[float]) -> tuple[float, float, float]:
    x, y, z, w = (float(q[0]), float(q[1]), float(q[2]), float(q[3])) if len(q) == 4 else (0.0, 0.0, 0.0, 1.0)
    # Return (rx, ry, rz) radians
    sinr = 2.0 * (w * x + y * z)
    cosr = 1.0 - 2.0 * (x * x + y * y)
    rx = math.atan2(sinr, cosr)
    sinp = max(-1.0, min(1.0, 2.0 * (w * y - z * x)))
    ry = math.asin(sinp)
    siny = 2.0 * (w * z + x * y)
    cosy = 1.0 - 2.0 * (y * y + z * z)
    rz = math.atan2(siny, cosy)
    return (rx, ry, rz)


def _part_from_display_nbt(kind: str, base_pos: list[float], nbt: dict, idx: int) -> dict:
    tr = nbt.get("transformation") if isinstance(nbt.get("transformation"), dict) else {}
    if isinstance(nbt.get("transformation"), list) and len(nbt["transformation"]) == 16:
        m = [float(v) for v in nbt["transformation"]]
        trans = [m[3], m[7], m[11]]
        scale = [
            math.sqrt(m[0] ** 2 + m[4] ** 2 + m[8] ** 2) or 1.0,
            math.sqrt(m[1] ** 2 + m[5] ** 2 + m[9] ** 2) or 1.0,
            math.sqrt(m[2] ** 2 + m[6] ** 2 + m[10] ** 2) or 1.0,
        ]
        quat = [0.0, 0.0, 0.0, 1.0]
    else:
        trans = [float(v) for v in (tr.get("translation") or [0.0, 0.0, 0.0])[:3]]
        scale = [float(v) for v in (tr.get("scale") or [1.0, 1.0, 1.0])[:3]]
        quat = [float(v) for v in (tr.get("left_rotation") or [0.0, 0.0, 0.0, 1.0])[:4]]

    pos = [round(base_pos[0] + trans[0], 4), round(base_pos[1] + trans[1], 4), round(base_pos[2] + trans[2], 4)]
    material = None
    label = kind
    if kind == "block_display":
        bs = nbt.get("block_state")
        if isinstance(bs, dict):
            material = bs.get("Name")
        elif isinstance(bs, str):
            material = bs
        label = material or "block_display"
    elif kind == "item_display":
        it = nbt.get("item")
        material = (it.get("id") if isinstance(it, dict) else str(it)) if it else "item_display"
        label = material
    elif kind == "text_display":
        material = "text_display"
        label = str(nbt.get("text", "text_display"))[:48]
        if tr.get("scale") is None:
            scale = [0.8, 0.25, 0.1]

    return {
        "id": f"part-{idx}",
        "kind": kind,
        "label": str(label),
        "material": material,
        "pos": pos,
        "scale": scale,
        "quat": quat,
        "euler": list(_quat_to_euler(quat)),
        "color": list(color_for_material(material or kind)),
        "billboard": nbt.get("billboard"),
    }


def load_scene(source: str | Path | dict | list, *, title: str | None = None) -> dict:
    """Parse .mcfunction, raw /summon commands, Resource Pack JSON, .bbmodel, or world.displays RPC output."""
    if isinstance(source, list):
        return _from_json_obj(source, title=title or "Live Server Scene")
    if isinstance(source, dict):
        if source.get("schema") == "enswright.scene3d/v1":
            return source
        return _from_json_obj(source, title=title or "Live Server Scene")

    text = None
    src_path = None
    raw_str = str(source).strip()
    if "\n" not in raw_str and len(raw_str) < 260:
        candidate = Path(raw_str)
        if candidate.is_file():
            src_path = candidate
            text = candidate.read_text(encoding="utf-8", errors="replace")
    if text is None:
        text = raw_str

    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and obj.get("schema") == "enswright.scene3d/v1":
                return obj
            return _from_json_obj(obj, title=title or (src_path.name if src_path else "3D Model"))
        except json.JSONDecodeError:
            pass

    parts = []
    idx = 0
    # Parse commands (.mcfunction or pasted /summon lines)
    for line in text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        clean = clean.lstrip("/")
        m = re.match(
            r"^(?:execute\b.*?\brun\s+)?summon\s+(?:minecraft:)?(block_display|item_display|text_display)\s+(\S+)\s+(\S+)\s+(\S+)(?:\s+(\{.*\}))?",
            clean,
        )
        if m:
            kind = m.group(1)
            base_pos = [_coord(m.group(2)), _coord(m.group(3)), _coord(m.group(4))]
            nbt = parse_snbt(m.group(5)) if m.group(5) else {}
            if not isinstance(nbt, dict):
                nbt = {}
            parts.append(_part_from_display_nbt(kind, base_pos, nbt, idx))
            idx += 1
            continue
        sb = re.match(r"^setblock\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", clean)
        if sb:
            mat = sb.group(4)
            parts.append({
                "id": f"block-{idx}",
                "kind": "block",
                "label": mat,
                "material": mat,
                "pos": [_coord(sb.group(1)), _coord(sb.group(2)), _coord(sb.group(3))],
                "scale": [1.0, 1.0, 1.0],
                "quat": [0.0, 0.0, 0.0, 1.0],
                "euler": [0.0, 0.0, 0.0],
                "color": list(color_for_material(mat)),
            })
            idx += 1

    if not parts and "{":
        # Raw single SNBT block_display fallback
        nbt = parse_snbt(stripped)
        if isinstance(nbt, dict) and ("block_state" in nbt or "transformation" in nbt):
            parts.append(_part_from_display_nbt("block_display", [0.0, 0.0, 0.0], nbt, 0))

    return {
        "schema": "enswright.scene3d/v1",
        "title": title or (src_path.name if src_path else "Block Display Scene"),
        "parts": parts,
    }


def _from_json_obj(obj, *, title: str) -> dict:
    parts = []
    if isinstance(obj, list):
        # world.displays RPC list
        for idx, d in enumerate(obj):
            kind = str(d.get("type", "BLOCK_DISPLAY")).lower()
            bs = d.get("block_state") or {}
            mat = bs.get("material") if isinstance(bs, dict) and bs.get("material") else (d.get("item") or {}).get("material")
            tr = d.get("transformation") or {}
            trans = tr.get("translation") or [0.0, 0.0, 0.0]
            scale = tr.get("scale") or ([1.4, 0.28, 0.06] if kind == "text_display" else [1.0, 1.0, 1.0])
            if kind == "text_display" and list(scale[:3]) == [1.0, 1.0, 1.0]:
                scale = [1.4, 0.28, 0.06]
            quat = tr.get("left_rotation") or [0.0, 0.0, 0.0, 1.0]
            parts.append({
                "id": d.get("uuid", f"disp-{idx}"),
                "kind": kind,
                "label": str(d.get("text") or mat or kind),
                "material": mat or kind,
                "pos": [float(d.get("x", 0)) + float(trans[0]), float(d.get("y", 0)) + float(trans[1]), float(d.get("z", 0)) + float(trans[2])],
                "scale": [float(s) for s in scale[:3]],
                "quat": [float(q) for q in quat[:4]],
                "euler": list(_quat_to_euler(quat)),
                "color": list(color_for_material(mat or kind)),
            })
    elif isinstance(obj, dict) and "blocks" in obj:
        for idx, b in enumerate(obj["blocks"]):
            mat = b.get("material", "stone")
            parts.append({
                "id": f"blk-{idx}",
                "kind": "block",
                "label": mat,
                "material": mat,
                "pos": [float(b["x"]), float(b["y"]), float(b["z"])],
                "scale": [1.0, 1.0, 1.0],
                "quat": [0.0, 0.0, 0.0, 1.0],
                "euler": [0.0, 0.0, 0.0],
                "color": list(color_for_material(mat)),
            })
    elif isinstance(obj, dict) and "elements" in obj:
        # Resource Pack model JSON or Blockbench .bbmodel (uses 16px = 1 block scale)
        is_bb = "meta" in obj or "resolution" in obj
        textures = obj.get("textures", {}) if isinstance(obj.get("textures"), dict) else {}
        default_tex = next(iter(textures.values()), "stone") if textures else "stone"
        for idx, el in enumerate(obj.get("elements", [])):
            frm = el.get("from", [0, 0, 0])
            to = el.get("to", [16, 16, 16])
            pos = [float(frm[0]) / 16.0, float(frm[1]) / 16.0, float(frm[2]) / 16.0]
            scale = [
                max(0.02, (float(to[0]) - float(frm[0])) / 16.0),
                max(0.02, (float(to[1]) - float(frm[1])) / 16.0),
                max(0.02, (float(to[2]) - float(frm[2])) / 16.0),
            ]
            rot = el.get("rotation")
            euler = [0.0, 0.0, 0.0]
            if isinstance(rot, dict) and "angle" in rot:
                ang = math.radians(float(rot["angle"]))
                axis = rot.get("axis", "y")
                euler = [ang if axis == "x" else 0.0, ang if axis == "y" else 0.0, ang if axis == "z" else 0.0]
            elif isinstance(rot, list) and len(rot) == 3:
                euler = [math.radians(float(a)) for a in rot]
            mat = el.get("name") if is_bb else default_tex
            parts.append({
                "id": f"elem-{idx}",
                "kind": "bbmodel" if is_bb else "model_element",
                "label": str(el.get("name") or f"element-{idx}"),
                "material": str(mat),
                "pos": pos,
                "scale": scale,
                "quat": [0.0, 0.0, 0.0, 1.0],
                "euler": euler,
                "color": list(color_for_material(str(mat))),
            })
        parts_out = {"schema": "enswright.scene3d/v1", "title": title, "parts": parts}
        overrides = []
        for ov in obj.get("overrides", []):
            pred = ov.get("predicate") or {}
            if "custom_model_data" in pred:
                overrides.append({"custom_model_data": pred["custom_model_data"], "model": ov.get("model")})
        if overrides:
            parts_out["custom_model_data_overrides"] = overrides
        anims = []
        for anim in obj.get("animations", []) if isinstance(obj.get("animations"), list) else []:
            anims.append({
                "name": anim.get("name", "anim"),
                "length": float(anim.get("length", 1.0)),
                "loop": anim.get("loop", "once"),
                "animators": len(anim.get("animators", {}) or {}),
            })
        if anims:
            parts_out["animations"] = anims
        return parts_out
    return {"schema": "enswright.scene3d/v1", "title": title, "parts": parts}


def audit_gui_layout(spec: dict) -> dict:
    """Validate 9x6 inventory slot bounds, overlaps, and custom font texture offset metadata."""
    size = int(spec.get("size", 27))
    items = spec.get("items", []) or []
    seen_slots: set[int] = set()
    issues: list[dict] = []
    for it in items:
        slot = int(it.get("slot", -1))
        if not 0 <= slot < size:
            issues.append({"code": "SLOT_OUT_OF_BOUNDS", "slot": slot, "size": size})
        elif slot in seen_slots:
            issues.append({"code": "DUPLICATE_SLOT", "slot": slot})
        seen_slots.add(slot)
        font_offset = it.get("font_offset")
        if font_offset is not None and not (-512 <= int(font_offset) <= 512):
            issues.append({"code": "FONT_OFFSET_EXTREME", "slot": slot, "font_offset": font_offset})
    return {
        "schema": "enswright.gui-audit/v1",
        "title": spec.get("title", "Inventory"),
        "size": size,
        "item_count": len(items),
        "issues": issues,
        "passed": len(issues) == 0,
    }


def analyze_scene(scene: dict) -> dict:
    parts = scene.get("parts", [])
    if not parts:
        return {
            "part_count": 0,
            "bounds": None,
            "materials": {},
            "anomalies": [{"code": "EMPTY_SCENE", "severity": "warning", "message": "No 3D parts or display entities found"}],
        }
    min_pt = [float("inf")] * 3
    max_pt = [float("-inf")] * 3
    materials: dict[str, int] = {}
    anomalies = []
    seen_boxes: list[tuple[str, tuple[float, ...]]] = []

    for p in parts:
        pos = p.get("pos", [0.0, 0.0, 0.0])
        scale = p.get("scale", [1.0, 1.0, 1.0])
        mat = str(p.get("material") or p.get("kind") or "unknown")
        materials[mat] = materials.get(mat, 0) + 1

        if p.get("kind") == "block_display" and not p.get("material"):
            anomalies.append({"code": "MISSING_BLOCK_STATE", "severity": "error", "part": p["id"], "message": "BlockDisplay has no block_state"})
        if any(s < 0 for s in scale):
            anomalies.append({"code": "NEGATIVE_SCALE", "severity": "warning", "part": p["id"], "scale": scale, "message": "Negative scale flips face normals"})
        if any(abs(s) < 1e-4 for s in scale):
            anomalies.append({"code": "ZERO_SCALE", "severity": "warning", "part": p["id"], "scale": scale, "message": "Near-zero scale makes axis invisible"})
        if any(abs(s) > 16 for s in scale):
            anomalies.append({"code": "EXTREME_SCALE", "severity": "warning", "part": p["id"], "scale": scale, "message": "Scale exceeds 16 blocks"})

        x0, x1 = sorted((pos[0], pos[0] + scale[0]))
        y0, y1 = sorted((pos[1], pos[1] + scale[1]))
        z0, z1 = sorted((pos[2], pos[2] + scale[2]))
        for i, (lo, hi) in enumerate(((x0, x1), (y0, y1), (z0, z1))):
            min_pt[i] = min(min_pt[i], lo)
            max_pt[i] = max(max_pt[i], hi)
        sig = (round(x0, 3), round(y0, 3), round(z0, 3), round(x1, 3), round(y1, 3), round(z1, 3))
        for prev_id, prev_sig in seen_boxes:
            if prev_sig == sig:
                anomalies.append({"code": "OVERLAPPING_DISPLAYS", "severity": "warning", "parts": [prev_id, p["id"]], "message": "Exact Z-fighting overlap between two parts"})
                break
        seen_boxes.append((p["id"], sig))

    # Check floating parts (far above ground min_y without neighbors)
    if len(parts) > 1:
        base_y = min_pt[1]
        for p in parts:
            y0 = min(p["pos"][1], p["pos"][1] + p["scale"][1])
            if y0 - base_y > 3.5:
                anomalies.append({"code": "FLOATING_PART", "severity": "info", "part": p["id"], "y_offset": round(y0 - base_y, 2)})

    return {
        "part_count": len(parts),
        "bounds": {
            "min": [round(v, 3) for v in min_pt],
            "max": [round(v, 3) for v in max_pt],
            "size": [round(max_pt[i] - min_pt[i], 3) for i in range(3)],
            "center": [round((min_pt[i] + max_pt[i]) / 2.0, 3) for i in range(3)],
        },
        "materials": materials,
        "anomalies": anomalies,
    }


def _rot_euler(pt: tuple[float, float, float], euler: list[float]) -> tuple[float, float, float]:
    x, y, z = pt
    rx, ry, rz = euler
    if rx:
        cx, sx = math.cos(rx), math.sin(rx)
        y, z = y * cx - z * sx, y * sx + z * cx
    if ry:
        cy, sy = math.cos(ry), math.sin(ry)
        x, z = x * cy + z * sy, -x * sy + z * cy
    if rz:
        cz, sz = math.cos(rz), math.sin(rz)
        x, y = x * cz - y * sz, x * sz + y * cz
    return (x, y, z)


def _encode_png(width: int, height: int, rgb_bytes: bytes) -> bytes:
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw.extend(rgb_bytes[y * stride:(y + 1) * stride])
    compressed = zlib.compress(bytes(raw), level=6)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


def _raster_poly(buf: bytearray, width: int, height: int, pts: list[tuple[float, float]], color: tuple[int, int, int]):
    ys = [p[1] for p in pts]
    y_min = max(0, int(math.floor(min(ys))))
    y_max = min(height - 1, int(math.ceil(max(ys))))
    r, g, b = color
    n = len(pts)
    for y in range(y_min, y_max + 1):
        scan_y = y + 0.5
        xs = []
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if (y1 <= scan_y < y2) or (y2 <= scan_y < y1):
                xs.append(x1 + (scan_y - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for j in range(0, len(xs) - 1, 2):
            x_start = max(0, int(math.ceil(xs[j])))
            x_end = min(width - 1, int(math.floor(xs[j + 1])))
            base = y * width * 3
            for x in range(x_start, x_end + 1):
                idx = base + x * 3
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b


def _render_angle_png(scene: dict, out_path: Path, yaw: float, pitch: float, label: str, width: int = 420, height: int = 340):
    parts = scene.get("parts", [])
    analysis = analyze_scene(scene)
    bounds = analysis["bounds"] or {"min": [-1, 0, -1], "max": [1, 2, 1], "center": [0, 1, 0], "size": [2, 2, 2]}
    cx, cy, cz = bounds["center"]
    span = max(*bounds["size"], 1.5)
    scale_px = min(width, height) * 0.62 / span
    cosy, siny = math.cos(yaw), math.sin(yaw)
    cosp, sinp = math.cos(pitch), math.sin(pitch)

    def proj(pt: tuple[float, float, float]) -> tuple[float, float, float]:
        x, y, z = pt[0] - cx, pt[1] - cy, pt[2] - cz
        x1, z1 = x * cosy - z * siny, x * siny + z * cosy
        y2, z2 = y * cosp - z1 * sinp, y * sinp + z1 * cosp
        return (width / 2.0 + x1 * scale_px, height / 2.0 - y2 * scale_px, z2)

    CUBE_FACES = [
        ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1), 1.00),
        ((1, 0, 0), (0, 0, 0), (0, 1, 0), (1, 1, 0), 0.72),
        ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0), 1.12),
        ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1), 0.54),
        ((1, 0, 1), (1, 0, 0), (1, 1, 0), (1, 1, 1), 0.86),
        ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0), 0.80),
    ]

    faces = []
    for p in parts:
        px, py, pz = p["pos"]
        sx, sy, sz = p["scale"]
        euler = p.get("euler", [0.0, 0.0, 0.0])
        rgb = p.get("color", [148, 163, 184])
        for f in CUBE_FACES:
            pts3 = []
            for corner in f[:4]:
                local = (corner[0] * sx, corner[1] * sy, corner[2] * sz)
                rx, ry, rz = _rot_euler(local, euler)
                pts3.append(proj((px + rx, py + ry, pz + rz)))
            depth = sum(pt[2] for pt in pts3) / 4.0
            shade = f[4]
            col = (
                min(255, max(0, int(rgb[0] * shade))),
                min(255, max(0, int(rgb[1] * shade))),
                min(255, max(0, int(rgb[2] * shade))),
            )
            faces.append((depth, [(pt[0], pt[1]) for pt in pts3], col))

    faces.sort(key=lambda item: item[0])

    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (width, height), (12, 16, 24))
        draw = ImageDraw.Draw(img)
        # Ground grid
        gy = bounds["min"][1]
        for g in range(-4, 5):
            a = proj((cx + g, gy, cz - 4))
            b = proj((cx + g, gy, cz + 4))
            draw.line([(a[0], a[1]), (b[0], b[1])], fill=(28, 36, 52), width=1)
            c = proj((cx - 4, gy, cz + g))
            d = proj((cx + 4, gy, cz + g))
            draw.line([(c[0], c[1]), (d[0], d[1])], fill=(28, 36, 52), width=1)
        for _d, pts2, col in faces:
            draw.polygon(pts2, fill=col, outline=(18, 22, 30))
        draw.rectangle([0, 0, width, 24], fill=(18, 24, 36))
        draw.text((10, 6), f"{label}  |  {len(parts)} parts", fill=(220, 232, 255))
        img.save(out_path)
    except ImportError:
        buf = bytearray([12, 16, 24] * (width * height))
        for _d, pts2, col in faces:
            _raster_poly(buf, width, height, pts2, col)
        out_path.write_bytes(_encode_png(width, height, bytes(buf)))


def _make_sheet(view_paths: list[Path], sheet_path: Path):
    try:
        from PIL import Image
        imgs = [Image.open(p) for p in view_paths]
        w, h = imgs[0].size
        sheet = Image.new("RGB", (w * 2, h * 2), (10, 14, 20))
        positions = [(0, 0), (w, 0), (0, h), (w, h)]
        for img, pos in zip(imgs, positions):
            sheet.paste(img, pos)
        sheet.save(sheet_path)
    except ImportError:
        if view_paths:
            sheet_path.write_bytes(view_paths[-1].read_bytes())


def render_preview(
    source: str | Path | dict,
    *,
    out: str | Path = ".enswright/preview3d",
    render_png: bool = True,
    studio_root: str | Path | None = ".enswright",
    title: str | None = None,
) -> dict:
    scene = load_scene(source, title=title)
    analysis = analyze_scene(scene)
    out_dir = Path(out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    scene_id = f"scene-{uuid.uuid4().hex[:10]}"

    views = {}
    sheet_path = None
    if render_png:
        angles = [
            ("front", 0.0, 0.05, "FRONT"),
            ("side", math.pi / 2.0, 0.05, "SIDE"),
            ("top", 0.0, 1.50, "TOP"),
            ("iso", 0.68, 0.52, "ISOMETRIC"),
        ]
        paths = []
        for name, yaw, pitch, lbl in angles:
            target = out_dir / f"{name}.png"
            _render_angle_png(scene, target, yaw, pitch, lbl)
            views[name] = str(target)
            paths.append(target)
        sheet_path = out_dir / "sheet.png"
        _make_sheet(paths, sheet_path)

    html_path = out_dir / "preview3d.html"
    scene_json = json.dumps({"scene": scene, "analysis": analysis}, ensure_ascii=False).replace("<", "\\u003c")
    html_body = f"""<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>{scene['title']} — EnsWright 3D</title>
<style>body{{margin:0;background:#0b0e14;color:#eef2ff;font:14px/1.5 system-ui,sans-serif;display:grid;grid-template-columns:1fr 320px;height:100vh}}
canvas{{width:100%;height:100%;display:block;cursor:grab}}aside{{border-left:1px solid #263044;padding:16px;overflow:auto;background:#111622}}
button{{background:#1a2130;border:1px solid #263044;color:#eef2ff;padding:6px 10px;border-radius:6px;margin:3px;cursor:pointer}}
pre{{background:#080b10;padding:10px;border-radius:6px;font-size:12px;overflow:auto}}</style></head>
<body><canvas id="c"></canvas><aside><h2>◆ {scene['title']}</h2>
<div><button onclick="setV(0.68,0.52)">İzometrik</button><button onclick="setV(0,0.05)">Ön</button><button onclick="setV(1.57,0.05)">Yan</button><button onclick="setV(0,1.48)">Üst</button></div>
<pre id="info"></pre></aside>
<script>const DATA={scene_json};document.getElementById('info').textContent=JSON.stringify(DATA.analysis,null,2);
const c=document.getElementById('c'),ctx=c.getContext('2d');let yaw=0.68,pitch=0.52,zoom=1,drag=false,lx=0,ly=0;
function setV(y,p){{yaw=y;pitch=p;draw()}}
c.onmousedown=e=>{{drag=true;lx=e.clientX;ly=e.clientY}};window.onmouseup=()=>drag=false;
window.onmousemove=e=>{{if(!drag)return;yaw+=(e.clientX-lx)*0.01;pitch=Math.max(-1.5,Math.min(1.5,pitch+(e.clientY-ly)*0.01));lx=e.clientX;ly=e.clientY;draw()}};
c.onwheel=e=>{{e.preventDefault();zoom=Math.max(0.3,Math.min(3.5,zoom*(e.deltaY>0?0.9:1.1)));draw()}};
function draw(){{const w=c.width=c.clientWidth,h=c.height=c.clientHeight;ctx.fillStyle='#080b10';ctx.fillRect(0,0,w,h);
const parts=DATA.scene.parts||[],b=DATA.analysis.bounds||{{center:[0,0,0],size:[2,2,2]}};
const [cx,cy,cz]=b.center,span=Math.max(...b.size,1.5),sp=(Math.min(w,h)*0.55/span)*zoom;
const cyy=Math.cos(yaw),syy=Math.sin(yaw),cpp=Math.cos(pitch),spp=Math.sin(pitch);
const proj=pt=>{{const x=pt[0]-cx,y=pt[1]-cy,z=pt[2]-cz,x1=x*cyy-z*syy,z1=x*syy+z*cyy,y2=y*cpp-z1*spp,z2=y*spp+z1*cpp;return[w/2+x1*sp,h/2-y2*sp,z2]}};
const CF=[[[0,0,1],[1,0,1],[1,1,1],[0,1,1],1],[[1,0,0],[0,0,0],[0,1,0],[1,1,0],0.72],[[0,1,0],[0,1,1],[1,1,1],[1,1,0],1.12],[[0,0,0],[1,0,0],[1,0,1],[0,0,1],0.55],[[1,0,1],[1,0,0],[1,1,0],[1,1,1],0.86],[[0,0,0],[0,0,1],[0,1,1],[0,1,0],0.8]];
const faces=[];for(const p of parts){{const [px,py,pz]=p.pos,[sx,sy,sz]=p.scale,rgb=p.color||[140,170,210];
for(const f of CF){{const pts=f.slice(0,4).map(k=>proj([px+k[0]*sx,py+k[1]*sy,pz+k[2]*sz]));faces.push({{pts,d:(pts[0][2]+pts[1][2]+pts[2][2]+pts[3][2])/4,col:`rgb(${{Math.min(255,Math.round(rgb[0]*f[4]))}},${{Math.min(255,Math.round(rgb[1]*f[4]))}},${{Math.min(255,Math.round(rgb[2]*f[4]))}})`}})}}}}
faces.sort((a,b)=>a.d-b.d);for(const f of faces){{ctx.fillStyle=f.col;ctx.strokeStyle='rgba(0,0,0,.35)';ctx.beginPath();ctx.moveTo(f.pts[0][0],f.pts[0][1]);for(let i=1;i<4;i++)ctx.lineTo(f.pts[i][0],f.pts[i][1]);ctx.closePath();ctx.fill();ctx.stroke()}}}}
window.onresize=draw;draw();</script></body></html>"""
    html_path.write_text(html_body, encoding="utf-8")

    scene_json_path = out_dir / "scene.json"
    scene_json_path.write_text(json.dumps({"scene": scene, "analysis": analysis}, indent=2, ensure_ascii=False), encoding="utf-8")

    sheet_rel = None
    if studio_root and sheet_path:
        sroot = Path(studio_root).resolve()
        if sheet_path.resolve().is_relative_to(sroot):
            sheet_rel = sheet_path.resolve().relative_to(sroot).as_posix()

    if studio_root:
        StudioBus(studio_root).save_scene3d(
            scene_id,
            {
                "title": scene["title"],
                "parts": scene["parts"],
                "analysis": analysis,
                "views": views,
                "sheet": str(sheet_path) if sheet_path else None,
                "sheet_rel": sheet_rel,
                "html": str(html_path),
            },
        )

    return {
        "schema": "enswright.preview3d/v1",
        "scene_id": scene_id,
        "title": scene["title"],
        "part_count": analysis["part_count"],
        "analysis": analysis,
        "views": views,
        "sheet": str(sheet_path) if sheet_path else None,
        "html": str(html_path),
        "scene_json": str(scene_json_path),
    }
