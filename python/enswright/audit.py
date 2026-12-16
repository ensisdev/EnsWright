"""Pre-release security, descriptor, Folia-compatibility, bytecode & runtime probe audit for Minecraft studios."""
from __future__ import annotations
import json
from pathlib import Path
import re
import time
import zipfile
from .content import lint, version_facts
from .fastboot import default_cache, default_dist_jar
from .telemetry_bus import StudioBus

DANGEROUS_BYTECODE_PATTERNS = [
    ("SHELL_EXEC", "high", re.compile(rb"java/lang/Runtime|java/lang/ProcessBuilder")),
    ("OP_ESCALATION", "medium", re.compile(rb"setOp|dispatchCommand")),
    ("FOLIA_SCHEDULER_RISK", "medium", re.compile(rb"getScheduler|BukkitScheduler")),
    ("RAW_SQL_DRIVER", "info", re.compile(rb"java/sql/DriverManager")),
    ("HARDCODED_SECRET", "high", re.compile(rb"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,})")),
]


def scan_jar_security(jar_path: Path) -> list[dict]:
    findings: list[dict] = []
    if not jar_path.is_file() or not zipfile.is_zipfile(jar_path):
        return findings
    with zipfile.ZipFile(jar_path) as z:
        names = z.namelist()
        # 1. Descriptor command permission checks
        for yml_name in ("plugin.yml", "paper-plugin.yml"):
            if yml_name in names:
                txt = z.read(yml_name).decode("utf-8", errors="replace")
                if "commands:" in txt and "permission:" not in txt:
                    findings.append({
                        "code": "COMMAND_WITHOUT_PERMISSION",
                        "severity": "warn",
                        "evidence": "static",
                        "file": yml_name,
                        "message": "Commands declared in descriptor without explicit permission nodes",
                    })
                if re.search(r"(?m)default:\s*true\b", txt):
                    findings.append({
                        "code": "PERMISSION_DEFAULT_TRUE",
                        "severity": "info",
                        "evidence": "static",
                        "file": yml_name,
                        "message": "A permission defaults to true; verify no administrative action is exposed",
                    })
                if "folia-supported: true" not in txt:
                    findings.append({
                        "code": "MISSING_FOLIA_MARKER",
                        "severity": "info",
                        "evidence": "static",
                        "file": yml_name,
                        "message": "Descriptor does not declare folia-supported: true",
                    })

        # 2. Bytecode constant-pool signal scan
        seen_signals: set[tuple[str, str]] = set()
        for entry in names:
            if not entry.endswith(".class"):
                continue
            raw = z.read(entry)
            for code, sev, pat in DANGEROUS_BYTECODE_PATTERNS:
                if pat.search(raw) and (code, entry) not in seen_signals:
                    seen_signals.add((code, entry))
                    findings.append({
                        "code": code,
                        "severity": sev,
                        "evidence": "static-bytecode",
                        "class": entry,
                        "message": f"Bytecode signal {code} detected in {entry}",
                    })
    return findings


def _run_mock_probe(jar_path: Path) -> dict:
    from .discovery import inspect_jar
    from .errors import CapabilityError
    from .lab import Lab
    import tempfile
    runtime = default_dist_jar("EnsWright-MockRuntime.jar")
    if not runtime.is_file():
        return {"ran": False, "reason": "EnsWright-MockRuntime.jar not built"}
    probe_results = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        lab = Lab(tmp)
        try:
            with lab.mock(runtime, [jar_path]) as session:
                cmds: list[str] = []
                plugins_loaded: list[str] = []
                try:
                    discovered = session.call("discover")
                    for plugin in discovered.get("plugins", []):
                        plugins_loaded.append(plugin.get("name", ""))
                        if isinstance(plugin.get("commands"), dict):
                            cmds.extend(plugin["commands"].keys())
                except CapabilityError:
                    import yaml
                    info = inspect_jar(jar_path)
                    for raw_desc in info.get("descriptors", {}).values():
                        desc = None
                        if isinstance(raw_desc, dict):
                            desc = raw_desc
                        elif isinstance(raw_desc, str):
                            try:
                                desc = yaml.safe_load(raw_desc)
                            except Exception:
                                desc = None
                        if isinstance(desc, dict):
                            if desc.get("name"):
                                plugins_loaded.append(str(desc["name"]))
                            if isinstance(desc.get("commands"), dict):
                                cmds.extend(desc["commands"].keys())
                p = session.player("AuditGuest", create=True)
                for cmd in sorted(set(cmds))[:20]:
                    try:
                        p.command(cmd)
                        msgs = p.messages()
                        probe_results.append({"command": cmd, "ok": True, "messages": msgs})
                    except Exception as exc:
                        probe_results.append({"command": cmd, "ok": False, "error": str(exc)})
                return {
                    "ran": True,
                    "evidence": "observed",
                    "plugins_loaded": [n for n in plugins_loaded if n],
                    "commands_probed": probe_results,
                    "crash_count": sum(1 for r in probe_results if not r["ok"]),
                }
        finally:
            lab.close()


def audit_artifact(
    artifact: str | Path,
    *,
    targets: tuple[str, ...] = (),
    version: str = "1.21.4",
    family: str = "paper",
    mock_probe: bool = True,
    accept_eula: bool = False,
    cache: str | Path | None = None,
    output: str | Path | None = None,
    studio_root: str | Path = ".enswright",
) -> dict:
    t0 = time.monotonic()
    path = Path(artifact).resolve()
    if not path.exists():
        raise FileNotFoundError(f"Artifact not found: {path}")

    cache_dir = default_cache(cache)
    facts = None
    if version and cache_dir.exists():
        try:
            facts = version_facts(version, cache_dir)
        except Exception:
            facts = None
    lint_report = lint(path, version=version, family=family, facts=facts)
    security_findings = scan_jar_security(path) if path.suffix.lower() == ".jar" else []
    probe_report = _run_mock_probe(path) if (mock_probe and path.suffix.lower() == ".jar") else {"ran": False}

    matrix_report = None
    if targets:
        from .content_runtime import matrix_smoke
        m_out = Path(output).resolve() / "matrix" if output else Path(studio_root).resolve() / "audit-matrix"
        matrix_report = matrix_smoke(
            list(targets),
            plugins=[str(path)],
            cache=str(cache_dir),
            output=m_out,
            accept_eula=accept_eula,
            fast=True,
            studio_root=studio_root,
        )

    high_sec = [f for f in security_findings if f["severity"] == "high"]
    crashes = probe_report.get("crash_count", 0) if probe_report.get("ran") else 0
    failed = (not lint_report["passed"]) or bool(high_sec) or crashes > 0 or (matrix_report is not None and not matrix_report["passed"])
    warned = bool(security_findings) and not failed
    verdict = "FAIL" if failed else "WARN" if warned else "PASS"

    report = {
        "schema": "enswright.audit/v1",
        "artifact": str(path),
        "verdict": verdict,
        "passed": not failed,
        "duration_ms": round((time.monotonic() - t0) * 1000, 1),
        "lint": lint_report,
        "security_findings": security_findings,
        "mock_probe": probe_report,
        "matrix": matrix_report,
        "limits": [
            "Static bytecode signals indicate API presence, not proven exploitability",
            "MockRuntime probe executes discovered root commands as an unprivileged player",
        ],
    }

    if output:
        out_dir = Path(output).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "audit-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    StudioBus(studio_root).save_run(
        f"audit-{path.stem}-{int(time.time())}",
        {
            "kind": "audit",
            "title": f"Audit {path.name} ({verdict})",
            "status": "passed" if not failed else "failed",
            "duration_ms": report["duration_ms"],
            "summary": {
                "verdict": verdict,
                "security_count": len(security_findings),
                "high_risk": len(high_sec),
                "mock_crashes": crashes,
            },
            "audit": report,
        },
    )
    return report
