"""Fast-boot optimizations, cache/JDK auto-discovery, hardlink placement, and template worlds."""
from __future__ import annotations
import os
from pathlib import Path
import re
import shutil

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def default_cache(explicit: str | Path | None = None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    env_cache = os.environ.get("ENSWRIGHT_CACHE")
    if env_cache:
        return Path(env_cache).resolve()
    for candidate in (
        Path.cwd() / ".enswright-cache",
        Path.cwd() / ".enslab-downloads",
        PROJECT_ROOT / ".enswright-cache",
        PROJECT_ROOT / ".enslab-downloads",
    ):
        if candidate.exists():
            return candidate.resolve()
    return (Path.cwd() / ".enswright-cache").resolve()


def default_dist_jar(filename: str) -> Path:
    for base in (Path.cwd() / "dist", PROJECT_ROOT / "dist"):
        candidate = base / filename
        if candidate.is_file():
            return candidate.resolve()
    return (PROJECT_ROOT / "dist" / filename).resolve()


def default_java(cache: str | Path | None = None, major: int = 21) -> str:
    env_java = os.environ.get("ENSWRIGHT_JAVA")
    if env_java and Path(env_java).exists():
        return str(Path(env_java).resolve())
    cache_dir = default_cache(cache)
    jdks_dir = cache_dir / "jdks"
    if jdks_dir.is_dir():
        patterns = [f"jdk-{major}*", f"jdk{major}*"]
        exe = "java.exe" if os.name == "nt" else "java"
        for pattern in patterns:
            for match in sorted(jdks_dir.glob(pattern), reverse=True):
                java_bin = match / "bin" / exe
                if java_bin.is_file():
                    return str(java_bin.resolve())
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        exe = "java.exe" if os.name == "nt" else "java"
        candidate = Path(java_home) / "bin" / exe
        if candidate.is_file():
            return str(candidate.resolve())
    return "java"


def fast_server_options(version: str = "1.21.4") -> dict[str, object]:
    m = re.match(r"^1\.(\d+)", str(version))
    minor = int(m.group(1)) if m else 21
    level_type = "FLAT" if minor < 19 else "minecraft\\:flat"
    return {
        "level-type": level_type,
        "generate-structures": False,
        "spawn-monsters": False,
        "spawn-animals": False,
        "spawn-npcs": False,
        "allow-nether": False,
        "view-distance": 4,
        "simulation-distance": 4,
        "sync-chunk-writes": False,
        "spawn-protection": 0,
        "max-tick-time": -1,
    }


def fast_jvm_args() -> tuple[str, ...]:
    # Faster cold startup for functional smoke/integration runs (not for JMH benchmarks).
    return ("-XX:+TieredCompilation", "-XX:TieredStopAtLevel=1")


def link_or_copy(src: str | Path, dst: str | Path) -> Path:
    source = Path(src).resolve()
    target = Path(dst)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return target
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
    return target


def world_template_dir(cache: str | Path, family: str, version: str) -> Path:
    safe_ver = re.sub(r"[^A-Za-z0-9._+-]", "_", str(version))
    safe_fam = re.sub(r"[^A-Za-z0-9._-]", "_", str(family).lower())
    return Path(cache).resolve() / "world-templates" / f"{safe_fam}-{safe_ver}"


def apply_world_template(cache: str | Path, family: str, version: str, server_dir: str | Path) -> bool:
    tpl = world_template_dir(cache, family, version)
    if not (tpl / "world").is_dir():
        return False
    dest = Path(server_dir) / "world"
    if dest.exists():
        return False
    shutil.copytree(tpl / "world", dest)
    for extra in ("world_nether", "world_the_end"):
        if (tpl / extra).is_dir() and not (Path(server_dir) / extra).exists():
            shutil.copytree(tpl / extra, Path(server_dir) / extra)
    return True


def save_world_template(cache: str | Path, family: str, version: str, server_dir: str | Path) -> bool:
    src_world = Path(server_dir) / "world"
    if not src_world.is_dir():
        return False
    tpl = world_template_dir(cache, family, version)
    if (tpl / "world").is_dir():
        return False
    tmp = tpl.with_name(tpl.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        (tmp / "world").parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src_world, tmp / "world")
        tmp.replace(tpl)
        return True
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        return False
