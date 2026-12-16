"""Bounded spark SamplerData reader based on the public protobuf field schema.

No generated code or viewer DOM dependency. Supports modern flat StackTraceNode
references and canonical proto-JSON. Unknown protobuf fields are ignored.
"""
from __future__ import annotations
import gzip
import json
import math
from pathlib import Path
import struct
from .errors import LabError

MAX_BYTES = 128 * 1024 * 1024


def varint(data, offset):
    value = 0
    for shift in range(0, 70, 7):
        if offset >= len(data): raise ValueError("Truncated protobuf varint")
        byte = data[offset]; offset += 1
        value |= (byte & 127) << shift
        if byte < 128: return value, offset
    raise ValueError("Oversized protobuf varint")


def fields(data):
    offset = 0
    while offset < len(data):
        tag, offset = varint(data, offset); number, wire = tag >> 3, tag & 7
        if number == 0: raise ValueError("Invalid protobuf field")
        if wire == 0: value, offset = varint(data, offset)
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
            value = data[offset:offset + size]; offset += size
            if len(value) != size: raise ValueError("Truncated fixed field")
        elif wire == 2:
            size, offset = varint(data, offset)
            if size > MAX_BYTES or offset + size > len(data): raise ValueError("Invalid protobuf length")
            value = data[offset:offset + size]; offset += size
        else: raise ValueError("Unsupported protobuf wire type")
        yield number, wire, value


def packed_ints(data):
    values, offset = [], 0
    while offset < len(data):
        value, offset = varint(data, offset); values.append(value)
    return values


def repeated(value, wire, kind):
    if kind == "int": return packed_ints(value) if wire == 2 else [value]
    if wire == 2:
        if len(value) % 8: raise ValueError("Invalid packed double")
        return list(struct.unpack("<" + "d" * (len(value) // 8), value))
    return [struct.unpack("<d", value)[0]]


def parse_node(data, thread=False):
    node = {"times": [], "childrenRefs": []}
    for number, wire, value in fields(data):
        if thread and number == 1: node["name"] = value.decode("utf-8", errors="replace")
        elif thread and number == 3: node.setdefault("children", []).append(parse_node(value))
        elif number == (4 if thread else 8): node["times"].extend(repeated(value, wire, "double"))
        elif number == (5 if thread else 9): node["childrenRefs"].extend(repeated(value, wire, "int"))
        elif not thread and number in (3, 4, 7): node[{3: "className", 4: "methodName", 7: "methodDesc"}[number]] = value.decode("utf-8", errors="replace")
        elif not thread and number in (5, 6) and wire == 0: node[{5: "parentLineNumber", 6: "lineNumber"}[number]] = value
    return node


def read_profile(path):
    path = Path(path)
    if path.stat().st_size > MAX_BYTES: raise ValueError("spark profile exceeds size limit")
    with path.open("rb") as stream:
        prefix = stream.read(2); stream.seek(0)
        if prefix == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=stream) as zipped: data = zipped.read(MAX_BYTES + 1)
        else: data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES: raise ValueError("Expanded profile exceeds size limit")
    if data.lstrip().startswith(b"{"):
        profile = json.loads(data)
        if "threads" not in profile: raise ValueError("Expected canonical spark SamplerData JSON")
        return profile
    profile = {"threads": [], "classSources": {}, "metadata": {}}
    for number, wire, value in fields(data):
        if number == 2 and wire == 2: profile["threads"].append(parse_node(value, thread=True))
        elif number == 3 and wire == 2:
            pair = {n: v.decode("utf-8", errors="replace") for n, w, v in fields(value) if n in (1, 2) and w == 2}
            if 1 in pair and 2 in pair: profile["classSources"][pair[1]] = pair[2]
        elif number == 1 and wire == 2:
            for field, kind, payload in fields(value):
                if field in (2, 3, 11, 12, 15, 16) and kind == 0:
                    profile["metadata"][{2: "startTime", 3: "interval", 11: "endTime", 12: "numberOfTicks", 15: "samplerMode", 16: "samplerEngine"}[field]] = payload
    if not profile["threads"]: raise ValueError("No spark sampler threads found")
    return profile


def analyze(profile, package_prefix=None, limit=30):
    if not 1 <= limit <= 1000: raise ValueError("Invalid result limit")
    findings, thread_reports = [], []
    sources = profile.get("classSources", profile.get("class_sources", {}))
    count = 0
    for thread in profile["threads"]:
        nodes = thread.get("children", [])
        total = sum(thread.get("times", []))
        if not math.isfinite(total) or total < 0: raise ValueError("Invalid thread weight")
        thread_reports.append({"name": thread.get("name"), "weight": total, "frames": len(nodes)})
        for node in nodes:
            count += 1
            if count > 1_000_000: raise ValueError("Too many stack frames")
            cls = node.get("className", node.get("class_name", ""))
            if package_prefix and not cls.startswith(package_prefix): continue
            inclusive = sum(node.get("times", []))
            refs = node.get("childrenRefs", node.get("children_refs", []))
            if any(not isinstance(ref, int) or ref < 0 or ref >= len(nodes) for ref in refs): raise ValueError("Invalid spark child reference")
            child_weight = sum(sum(nodes[ref].get("times", [])) for ref in refs)
            if not math.isfinite(inclusive) or inclusive < 0: raise ValueError("Invalid frame weight")
            findings.append({"thread": thread.get("name"), "class": cls,
                "method": node.get("methodName", node.get("method_name")), "descriptor": node.get("methodDesc"),
                "line": node.get("lineNumber", node.get("line_number")),
                "inclusiveWeight": inclusive, "selfWeight": max(0, inclusive - child_weight),
                "threadPercent": inclusive / total * 100 if total else None, "source": sources.get(cls)})
    findings.sort(key=lambda row: row["selfWeight"], reverse=True)
    return {"schema": "enswright.spark-analysis/v1", "metadata": profile.get("metadata", {}),
        "threads": thread_reports, "hotspots": findings[:limit], "matched_frames": len(findings),
        "limits": ["Weights retain spark sampler units; allocation profiles are not CPU milliseconds",
                   "Inclusive frames overlap; do not add their percentages", "Hotspots are evidence, not proof of a defect"]}
