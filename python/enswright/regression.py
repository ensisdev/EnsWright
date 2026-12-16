"""First-parent Git regression bisection in exported snapshots, no checkout/reset."""
import json
from pathlib import Path
import subprocess
import tarfile
from .experiments import command


def git(repo, *args):
    result = subprocess.run(["git","-C",str(repo),*args],capture_output=True,text=True,timeout=30)
    if result.returncode: raise ValueError(result.stderr.strip())
    return result.stdout.strip()


def run_bisect(plan, output):
    if plan.get("schema") != "enswright.bisect/v1": raise ValueError("Expected enswright.bisect/v1")
    repo, output = Path(plan["repository"]).resolve(), Path(output).resolve()
    top = Path(git(repo,"rev-parse","--show-toplevel")).resolve()
    if output.is_relative_to(top): raise ValueError("Bisect output must be outside repository")
    if output.exists() and any(output.iterdir()): raise ValueError("Use a new output directory")
    good = git(repo,"rev-parse","--verify","--end-of-options",plan["good"]+"^{commit}")
    bad = git(repo,"rev-parse","--verify","--end-of-options",plan["bad"]+"^{commit}")
    history = git(repo,"rev-list","--first-parent","--max-count=10001",bad).splitlines()
    if good not in history: raise ValueError("good must be on bad's first-parent history (max 10000 commits)")
    commits = list(reversed(history[:history.index(good)+1]))
    if len(commits)<2 or len(commits)>10000: raise ValueError("Need 2..10000 commits")
    oracle = plan["oracle"]
    repeats = plan.get("repetitions",1)
    if not isinstance(repeats,int) or not 1<=repeats<=10: raise ValueError("repetitions must be 1..10")
    before = {"head":git(repo,"rev-parse","HEAD"),"status":git(repo,"status","--porcelain=v1","-uall")}
    output.mkdir(parents=True,exist_ok=True)
    tested = {}
    def evaluate(index):
        sha = commits[index]; directory = output/sha; directory.mkdir()
        archive = directory/"source.tar"
        with archive.open("wb") as target:
            subprocess.run(["git","-C",str(repo),"archive","--format=tar",sha],stdout=target,stderr=subprocess.PIPE,timeout=60,check=True)
        if archive.stat().st_size>256*1024*1024: raise ValueError("Git snapshot exceeds 256MiB")
        source = directory/"source"; source.mkdir()
        with tarfile.open(archive) as stream:
            members = stream.getmembers()
            if len(members)>100000 or any(not (m.isfile() or m.isdir()) for m in members):
                raise ValueError("Snapshots require ordinary files/directories; symlinks/submodules need an explicit fixture")
            for member in members:
                path = (source/member.name).resolve()
                if not path.is_relative_to(source): raise ValueError("Unsafe Git archive path")
            stream.extractall(source,filter="data")
        archive.unlink()
        row = {"commit":sha,"index":index,"status":"skip","runs":[]}; tested[index]=row
        for number, argv in enumerate(plan.get("build",[])):
            result = command(argv,source,directory/f"build-{number}.log",plan.get("timeout_seconds",180))
            row["runs"].append(result)
            if result["timeout"] or result["exit_code"]!=0:
                row["reason"]="build-failed-or-timeout"; return
        statuses = []
        for number in range(repeats):
            result = command(oracle,source,directory/f"oracle-{number}.log",plan.get("timeout_seconds",180))
            row["runs"].append(result)
            statuses.append("skip" if result["timeout"] or result["exit_code"]==125 else "good" if result["exit_code"]==0 else "bad")
        row["status"] = statuses[0] if len(set(statuses))==1 else "skip"
        if row["status"]=="skip": row["reason"]="oracle-skipped-timeout-or-flaky"
        (output/"bisect-progress.json").write_text(json.dumps(list(tested.values()),indent=2))
    evaluate(0); evaluate(len(commits)-1)
    lo, hi = 0,len(commits)-1
    valid = tested[lo]["status"]=="good" and tested[hi]["status"]=="bad"
    if valid:
        while hi-lo>1:
            available = [i for i in range(lo+1,hi) if i not in tested]
            if not available: break
            middle = (lo+hi)//2
            index = min(available,key=lambda i:abs(i-middle))
            evaluate(index)
            if tested[index]["status"]=="good": lo=index
            elif tested[index]["status"]=="bad": hi=index
    after = {"head":git(repo,"rev-parse","HEAD"),"status":git(repo,"status","--porcelain=v1","-uall")}
    identified = valid and hi-lo==1
    report = {"schema":"enswright.bisect-result/v1", "status":"identified" if identified else "inconclusive" if valid else "invalid-endpoints",
        "first_bad_commit":commits[hi] if identified else None,
        "candidates":commits[lo+1:hi+1] if valid else [], "tested":list(tested.values()),
        "repository_head_and_status_unchanged":before==after,
        "limits":["Assumes a monotonic regression along first-parent history; reversions/nonmonotonic failures require a full scan", "Exit 0=good, 125=skip, other nonzero=bad; build failures/timeouts/flaky repeats skip", "Snapshots exclude uncommitted changes, submodules, LFS hydration and .git; provide build fixtures for those", "For performance use a repeated statistical oracle, not wall-clock startup timing"]}
    (output/"bisect.json").write_text(json.dumps(report,indent=2)); return report
