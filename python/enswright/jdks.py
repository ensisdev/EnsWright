"""Checksum-verified Eclipse Temurin JDKs, so 1.8 → 26.x servers can each run on the Java they were built for."""
import os, platform, shutil, subprocess, tarfile, zipfile
from pathlib import Path
from .provision import fetch, get_json

API = "https://api.adoptium.net/v3/assets/latest/{major}/hotspot?architecture={arch}&image_type=jdk&os={os}&vendor=eclipse"
MAJORS = (8, 11, 16, 17, 21, 25)


def _platform():
    system = {"Windows": "windows", "Linux": "linux", "Darwin": "mac"}.get(platform.system())
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "aarch64", "aarch64": "aarch64"}.get(platform.machine().lower())
    if not system or not arch:
        raise ValueError("Unsupported host for Temurin provisioning: " + platform.system() + "/" + platform.machine())
    return system, arch


def _safe_extract(archive, target):
    target = target.resolve()
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for entry in z.infolist():
                destination = (target / entry.filename).resolve()
                if not destination.is_relative_to(target):
                    raise ValueError("Archive entry escapes the JDK directory: " + entry.filename)
            z.extractall(target)
    else:
        with tarfile.open(archive) as t:
            t.extractall(target, filter="data")


def _move_dir(source, target):
    # Antivirus scanners briefly lock freshly extracted files on Windows; retry, then fall back to copying.
    import time
    for attempt in range(8):
        try:
            source.rename(target)
            return
        except PermissionError:
            time.sleep(0.25 * (attempt + 1))
    shutil.copytree(source, target)


def java_executable(home):
    home = Path(home)
    for candidate in (home / "bin" / "java.exe", home / "bin" / "java", home / "Contents" / "Home" / "bin" / "java"):
        if candidate.is_file():
            return candidate
    raise ValueError("No java executable under " + str(home))


def provision(major, cache):
    """Downloads (once) and returns the java executable for a Temurin feature release."""
    if major not in MAJORS:
        raise ValueError(f"Supported Java majors: {MAJORS}")
    system, arch = _platform()
    root = Path(cache).resolve() / "jdks"
    home_marker = root / f"temurin-{major}-{system}-{arch}.home"
    if home_marker.is_file():
        home = Path(home_marker.read_text(encoding="utf-8").strip())
        try:
            return {"major": major, "java": str(java_executable(home)), "home": str(home), "cached": True}
        except ValueError:
            pass
    asset = get_json(API.format(major=major, arch=arch, os=system))
    if not asset:
        raise ValueError(f"Adoptium has no Temurin {major} JDK for {system}/{arch}")
    package = asset[0]["binary"]["package"]
    if not package["link"].startswith("https://github.com/adoptium/"):
        raise ValueError("Unexpected JDK download origin: " + package["link"])
    archive = fetch(package["link"], root / "archives" / package["name"], package["checksum"], "sha256")
    target = root / asset[0]["release_name"]
    if not target.exists():
        staging = root / (asset[0]["release_name"] + ".partial")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        _safe_extract(archive, staging)
        children = [p for p in staging.iterdir() if p.is_dir()]
        _move_dir(children[0] if len(children) == 1 else staging, target)
        shutil.rmtree(staging, ignore_errors=True)
    java = java_executable(target)
    version = subprocess.run([str(java), "-version"], capture_output=True, text=True, timeout=60).stderr.splitlines()[:1]
    home_marker.write_text(str(target), encoding="utf-8")
    return {"major": major, "java": str(java), "home": str(target), "release": asset[0]["release_name"],
            "sha256": package["checksum"], "version_line": version[0] if version else None, "cached": False}


def cached_runtimes(cache, majors=MAJORS):
    """Discover already-cached JDKs (markers or extracted folders) without making network requests."""
    system, arch = _platform()
    root = Path(cache).resolve() / "jdks"
    found = {}
    if not root.exists():
        return found
    for major in majors:
        marker = root / f"temurin-{major}-{system}-{arch}.home"
        if marker.is_file():
            try:
                found[str(major)] = str(java_executable(Path(marker.read_text(encoding="utf-8").strip())))
                continue
            except (OSError, ValueError):
                pass
        for pattern in (f"jdk-{major}*", f"jdk{major}u*", f"jdk{major}-*"):
            for candidate in sorted(root.glob(pattern)):
                if candidate.is_dir():
                    try:
                        found[str(major)] = str(java_executable(candidate))
                        break
                    except ValueError:
                        pass
            if str(major) in found:
                break
    return found


def runtimes(cache, majors=MAJORS):
    """Mapping accepted by runtimes.start(java_runtimes=...)."""
    return {str(major): provision(major, cache)["java"] for major in majors}
