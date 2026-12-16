"""Isolated Fabric launch profiles for fixed visual acceptance scenarios."""
import json
from pathlib import Path
import shutil
import time
from .scenario import execute
from .visual import compare_images
from .errors import LabError


def run_visual_matrix(session, plan, output):
    if plan.get("schema") != "enswright.visual-matrix/v1": raise ValueError("Expected enswright.visual-matrix/v1")
    variants = plan["variants"]
    if not 1<=len(variants)<=32 or len({v["name"] for v in variants})!=len(variants): raise ValueError("Need 1..32 unique variants")
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()): raise ValueError("Use a new output directory")
    output.mkdir(parents=True,exist_ok=True)
    rows = []
    for index, variant in enumerate(variants):
        directory = output/f"variant-{index}"; game = directory/"game"; (game/"mods").mkdir(parents=True)
        row = {"name":variant["name"],"profile":variant,"passed":False}; rows.append(row)
        client = None
        try:
            launch = plan["launch"]
            argv = list(launch["argv"])
            for flag in ("--gameDir","--width","--height"):
                if argv.count(flag)!=1: raise ValueError(f"Launch argv needs exactly one {flag}")
            argv[argv.index("--gameDir")+1]=str(game)
            for flag,key,default in (("--width","width",1280),("--height","height",720)):
                value=variant.get(key,default)
                if not isinstance(value,int) or not 320<=value<=4096: raise ValueError("Dimensions must be 320..4096")
                argv[argv.index(flag)+1]=str(value)
            for jar in plan["mods"]: shutil.copy2(jar,game/"mods"/Path(jar).name)
            packs = variant.get("resourcepacks",[])
            names = []
            for pack in packs:
                pack=Path(pack)
                if not pack.is_file() or pack.suffix.lower()!=".zip": raise ValueError("Resource packs must be ZIP files")
                (game/"resourcepacks").mkdir(exist_ok=True)
                name=f"{len(names)}-{pack.name}"; shutil.copy2(pack,game/"resourcepacks"/name); names.append("file/"+name)
            scale=variant.get("gui_scale",2); language=variant.get("language","en_us")
            if not isinstance(scale,int) or not 0<=scale<=8: raise ValueError("gui_scale must be 0..8")
            if not isinstance(language,str) or not language.replace('_','').isalnum(): raise ValueError("Invalid language code")
            (game/"options.txt").write_text(f"guiScale:{scale}\nlang:{language}\nresourcePacks:{json.dumps(['vanilla',*names])}\n")
            client=session.launch_client(argv,str(game),timeout=plan.get("launch_timeout",180))
            deadline=time.monotonic()+plan.get("ready_timeout",120)
            while True:
                state=client.call("client.state")
                if state.get("overlay")=="" and state.get("screen"): break
                if time.monotonic()>deadline: raise LabError("CLIENT_NOT_READY","Initial resource loading did not finish")
                time.sleep(.2)
            result=execute(session,plan["scenario"],{"client":client})
            row["scenario"]=result
            if not result["passed"]: continue
            # Scenario must open and settle a scene. Capture after two additional frames.
            frames=client.call("client.state")["renderedFrames"]
            client.wait_for("client.state",lambda s:s["renderedFrames"]>=frames+2 and s.get("overlay")=="",timeout=30)
            screenshot=directory/"actual.png"
            captured = client.call("client.screenshot",filename="matrix.png")
            shutil.copy2(captured["path"], screenshot)
            row["screenshot"]=str(screenshot)
            if variant.get("baseline"):
                row["comparison"]=compare_images(variant["baseline"],screenshot,output=directory/"diff.png",**variant.get("compare",{}))
                row["passed"]=row["comparison"]["passed"]
            else:
                row["status"]="captured-ungraded"; row["passed"]=None
        except (LabError,OSError,ValueError,KeyError,ImportError) as exc:
            row["error"]=str(exc)
        finally:
            if client: client.close()
        (output/"visual-matrix-progress.json").write_text(json.dumps(rows,indent=2))
    report={"schema":"enswright.visual-matrix-result/v1","passed":False if any(r["passed"] is False for r in rows) else None if any(r["passed"] is None for r in rows) else True,
        "results":rows,"limits":["Profiles use the supplied pinned Fabric bridge, not automatic cross-version compatibility", "Fresh game directories; server state must be reset by each scenario", "No baseline means capture only; dynamic regions need masks", "Resource-pack activation and custom models require scenario-specific visual inspection"]}
    (output/"visual-matrix.json").write_text(json.dumps(report,indent=2)); return report
