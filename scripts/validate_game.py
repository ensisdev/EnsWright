#!/usr/bin/env python3
"""Actual Paper + optional protocol players + optional Fabric visual client.

Run with an accepted Minecraft EULA and an existing display (Xvfb is suitable).
Only evidence is copied into output; game binaries/worlds remain in run storage.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import time
from enswright import Lab
from enswright.spark import read_profile, analyze

PROJECT = Path(__file__).resolve().parents[1]


def validate(args):
    lab = Lab(args.runs, args.java)
    output = Path(args.output).resolve(); output.mkdir(parents=True, exist_ok=True)
    result = {"schema": "enswright.game-validation/v1", "passed": False, "checks": []}
    try:
        with lab.paper(args.paper, PROJECT / "dist/EnsWright-PaperBridge.jar", [PROJECT / "dist/EnsWright-Fixture.jar"],
            accept_eula=args.accept_eula, timeout=180, game_port=args.port, jvm_args=args.jvm_arg) as server:
            print("Paper ready", flush=True)
            server.jfr_start(duration_seconds=180)
            server.call("console.command", command="spark profiler start --thread * --force-java-sampler")
            if args.bot_driver:
                bots = lab.bots(args.bot_driver)
                for index in range(2):
                    name = f"EnsWrightBot{index}"
                    bots.call("bot.create", name=name, port=args.port)
                    bots.call("player.command", player=name, command="labmenu")
                    menu = bots.wait_for("inventory.snapshot", lambda v: v["title"] == "EnsWright Market", player=name)
                    bots.call("inventory.click", player=name, slot=13)
                    bots.call("inventory.close", player=name)
                    messages = []
                    def received(value):
                        messages.extend(value)
                        return "Purchase accepted" in messages and "Market closed" in messages
                    bots.wait_for("player.messages", received, player=name)
                    inventory = server.call("inventory.snapshot", player=name)
                    assert any(item["material"] == "DIAMOND_SWORD" for item in inventory["playerItems"])
                    result["checks"].append({"kind": "protocol-menu", "name": name, "menu": menu, "messages": messages})
                (output / "bots.json").write_text(json.dumps(bots.report(), indent=2))
                bots.close()
                server.wait_for("player.list", lambda values: not values, timeout=15)
            if args.client_launch:
                launch = json.loads(Path(args.client_launch).read_text())
                mod_directory = Path(launch["cwd"]) / "mods"
                mod_directory.mkdir(exist_ok=True)
                shutil.copy2(PROJECT / "dist/EnsWright-ClientBridge-1.21.4.jar", mod_directory / "EnsWright-ClientBridge.jar")
                if args.fabric_api: shutil.copy2(args.fabric_api, mod_directory / "fabric-api.jar")
                client = server.launch_client(launch["argv"], launch["cwd"], timeout=180)
                print("Client bridge ready", flush=True)
                client.wait_for("client.state", lambda value: value["overlay"] == "" and value["screen"] != "", timeout=90)
                client.call("client.connect", host="127.0.0.1", port=args.port)
                client.wait_for("client.state", lambda value: value["connected"], timeout=60)
                client.call("player.command", command="labmenu")
                menu = client.wait_for("inventory.snapshot", lambda value: value["title"] == "EnsWright Market", timeout=30)
                frames = client.call("client.state")["renderedFrames"]
                client.wait_for("client.state", lambda value: value["renderedFrames"] >= frames + 2 and value["overlay"] == "" and value["title"] == "EnsWright Market", timeout=60)
                screenshot = client.call("client.screenshot", filename="enswright-market.png")
                assert client.call("client.screen")["title"] == "EnsWright Market"
                shutil.copy2(screenshot["path"], output / "market.png")
                client.call("inventory.click", slot=13)
                client.call("client.key", key=256)
                messages = []
                def received(value):
                    messages.extend(value)
                    return "Purchase accepted" in messages and "Market closed" in messages
                client.wait_for("player.messages", received, timeout=20)
                result["checks"].append({"kind": "visual-menu", "menu": menu, "messages": messages, "screenshot": "market.png"})
                client.call("player.command", command="labhud")
                observed = client.wait_for("events", lambda value: any(event["type"] == "hud.title" for event in value["events"]), timeout=15)
                titles = [event for event in observed["events"] if event["type"] in ("hud.title", "hud.subtitle", "hud.bossbar-update", "world.sound-packet", "world.particle-packet")]
                assert any(event["type"] == "hud.title" and event["data"]["text"] == "EnsWright Title" for event in titles)
                result["checks"].append({"kind": "hud-events", "observations": titles})
                (output / "client.json").write_text(json.dumps(client.report(), indent=2))
            server.call("console.command", command="spark profiler stop --save-to-file")
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                profiles = list(server.directory.rglob("*.sparkprofile"))
                if profiles:
                    try:
                        summary = analyze(read_profile(profiles[-1]))
                        shutil.copy2(profiles[-1], output / "profile.sparkprofile")
                        (output / "spark.json").write_text(json.dumps(summary, indent=2))
                        result["checks"].append({"kind": "spark-profile", "threads": len(summary["threads"])})
                        break
                    except (ValueError, OSError): pass
                time.sleep(.2)
            else: raise RuntimeError("No readable spark profile exported")
            recording = server.jfr_stop()
            assert Path(recording["path"]).read_bytes()[:4] == b"FLR\x00"
            shutil.copy2(recording["path"], output / "recording.jfr")
            result["checks"].append({"kind": "jfr", "file": "recording.jfr"})
            (output / "server.json").write_text(json.dumps(server.report(), indent=2))
            result["passed"] = True
    except Exception as error:
        result["error"] = {"message": str(error), "details": getattr(error, "details", None)}
        raise
    finally:
        lab.close()
        (output / "result.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--paper", required=True)
    parser.add_argument("--java")
    parser.add_argument("--runs", default=".enslab-game-runs")
    parser.add_argument("--output", default="verification/game")
    parser.add_argument("--port", type=int, default=25589)
    parser.add_argument("--accept-eula", action="store_true")
    parser.add_argument("--bot-driver")
    parser.add_argument("--client-launch")
    parser.add_argument("--fabric-api")
    parser.add_argument("--jvm-arg", action="append", default=[])
    args = parser.parse_args()
    print(json.dumps(validate(args), indent=2))
