"""Bounded menu discovery through real plugin execution, not source guesses."""
import hashlib
import json
from pathlib import Path
from .errors import LabError


def explore_menus(session_factory, player_name, commands, *, max_states=20, max_depth=2, output=None):
    if not 1 <= max_states <= 200 or not 0 <= max_depth <= 8: raise ValueError("Invalid exploration bounds")
    queue = [(command, []) for command in commands]
    states, edges, errors, seen, runs = [], [], [], set(), 0
    while queue and len(states) < max_states and runs < max_states * 10:
        command, clicks = queue.pop(0); runs += 1
        try:
            with session_factory() as session:
                session.player(player_name, create=True)
                session.player(player_name).command(command)
                for slot in clicks: session.player(player_name).click(slot)
                menu = session.player(player_name).inventory()
                signature = hashlib.sha256(json.dumps(menu, sort_keys=True).encode()).hexdigest()
                if signature in seen: continue
                seen.add(signature)
                states.append({"id": signature, "command": command, "clicks": clicks, "inventory": menu})
                if len(clicks) < max_depth:
                    for item in menu.get("items", []):
                        path = clicks + [item["slot"]]
                        edges.append({"from": signature, "action": {"slot": item["slot"]}, "replay": {"command": command, "clicks": path}})
                        queue.append((command, path))
        except LabError as exc: errors.append({"command": command, "clicks": clicks, "error": exc.as_dict()})
    report = {"schema": "enswright.menu-graph/v1", "states": states, "edges": edges, "errors": errors,
        "runs": runs, "pending_paths": len(queue), "bounded": bool(queue),
        "limits": ["Factory must provide a clean mock session; each branch starts fresh", "Only discovered occupied-slot clicks explored",
                   "No claim of exhaustive command, permission, or world coverage"]}
    if output: Path(output).write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report
