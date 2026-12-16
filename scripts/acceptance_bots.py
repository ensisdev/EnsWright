"""Real-server acceptance for protocol-bot world interaction: blocks, items, entities, chat, kicks and resource packs.

  python scripts/acceptance_bots.py --cache .enslab-downloads --output .enslab-game-runs/bots [--version 1.21.4]
Accepts the Minecraft EULA for the local test server it creates.
"""
import argparse, json, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from enswright import Lab, runtimes, jdks  # noqa: E402

PACK_HASH = "0123456789abcdef0123456789abcdef01234567"


def until(predicate, timeout=15, interval=0.25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--version", default="1.21.4")
    args = parser.parse_args()
    cache, out = Path(args.cache).resolve(), Path(args.output).resolve() / f"{args.version}-{int(time.time())}"
    java = jdks.runtimes(cache, (8, 17, 21, 25))
    port = __import__("enswright.lab", fromlist=["unused_port"]).unused_port()
    prepared = runtimes.prepare("paper", args.version, cache, out / "server", accept_eula=True, game_port=port,
                                server_options={"resource-pack": "https://example.invalid/lab-pack.zip", "resource-pack-sha1": PACK_HASH, "resource-pack-hash": PACK_HASH,
                                                "gamemode": "survival", "max-players": 10})
    (out / "server/bukkit.yml").write_text("settings:\n  connection-throttle: -1\n", encoding="utf-8")
    lab = Lab(out / "lab", java=java["21"])
    rows = []

    def check(name, passed, detail=""):
        rows.append({"name": name, "passed": bool(passed), "detail": str(detail)[:400]})
        print(("  PASS " if passed else "  FAIL ") + name + ("" if passed else f" — {detail}"), flush=True)

    server = bots = None
    try:
        launched = runtimes.start(lab, prepared["manifest"], mode="console", java_runtimes=java, ready_timeout=300)
        server = launched["capture"]
        log = Path(lab.profiler.call("process.status", capture=server)["directory"]) / "process.log"
        console = lambda line: lab.profiler.call("process.send", capture=server, text=line)
        bots = lab.bots(ROOT / "bot-runtime/index.mjs", timeout=120)
        bots.call("bot.create", name="Builder", port=port, version=args.version)
        offer = until(lambda: bots.call("resourcepack.state", player="Builder"), 10)
        check("Server resource pack offer is captured with URL and hash", offer and offer["url"].endswith("lab-pack.zip") and (offer["hash"] or "").lower() == PACK_HASH, offer)

        state = bots.call("player.state", player="Builder")
        x, y, z = (int(state["position"][k] // 1) for k in ("x", "y", "z"))
        below = until(lambda: bots.call("world.block", player="Builder", x=x, y=y - 1, z=z), 10)
        check("World block under the bot is readable", below and below["name"] not in ("air", None), below)

        # The lab flat world is a single bedrock layer, so place a block on it first and dig that one.
        legacy = tuple(int(v) for v in args.version.split(".")[:2]) < (1, 13)
        plank = "planks" if legacy else "oak_planks"  # 1.8–1.12 used data values instead of per-wood item ids
        console(f"give Builder minecraft:{plank} 4")
        until(lambda: any(i["material"] == plank for i in bots.call("inventory.snapshot", player="Builder")["items"]), 10)
        bots.call("player.equip", player="Builder", item=plank)
        placed = bots.call("player.place", player="Builder", x=x + 1, y=y - 1, z=z, face="up")
        check("Placing a held block puts it in the world", placed["placed"] and placed["placed"]["name"] == plank, placed)
        target = (x + 1, y, z)
        dug = bots.call("player.dig", player="Builder", x=target[0], y=target[1], z=target[2])
        check("Digging a block removes it", dug["now"] is None or dug["now"]["name"] == "air", dug)
        check("Server confirms the break (no ghost block)", until(lambda: (bots.call("world.block", player="Builder", x=target[0], y=target[1], z=target[2]) or {}).get("name") == "air", 5))

        bots.call("player.chat", player="Builder", message="lab-chat-ok")
        check("Plain chat reaches the server", until(lambda: "lab-chat-ok" in log.read_text(encoding="utf-8", errors="replace"), 10))

        console("execute Builder ~ ~ ~ summon Pig ~2 ~ ~ {NoAI:1}" if legacy else "execute at Builder run summon minecraft:pig ~2 ~ ~ {NoAI:1b}")
        pig = until(lambda: next((e for e in bots.call("entities.nearby", player="Builder", radius=8) if (e["name"] or "").lower() == "pig"), None), 10)
        check("Summoned entity is visible to the bot", pig, pig)
        if pig:
            bots.call("player.attack", player="Builder", entityId=pig["id"])
            hurt = until(lambda: any(e["type"] == "entity.hurt" and e["data"]["id"] == pig["id"] for e in bots.call("events")["events"]), 10)
            check("Bot observes the hurt animation of the entity it attacked", hurt)
            time.sleep(1)
            mark = len(log.read_text(encoding="utf-8", errors="replace"))
            if not legacy:
                console("data get entity @e[type=minecraft:pig,limit=1,sort=nearest] Health")
            plain = lambda: re.sub(r"\x1b\[[0-9;]*m", "", log.read_text(encoding="utf-8", errors="replace")[mark:])
            reading = until(lambda: re.search(r"entity data: ([0-9.]+)f", plain()), 10)
            if not legacy:  # /data does not exist before 1.13
                check("Attack damaged the entity (server-side health below 10)", reading and float(reading.group(1)) < 10, reading and reading.group(0))

        console("kick Builder lab-kick-reason")
        kicked = until(lambda: bots.call("player.state", player="Builder")["kick"], 20)  # 1.8 servers apply console kicks with a delay
        check("Kick reason is recorded", kicked and "lab-kick-reason" in kicked["reason"], kicked)
    except Exception as error:
        check("Bot acceptance completed", False, f"{type(error).__name__}: {error}")
    finally:
        if bots:
            bots.close()
        if server:
            lab.profiler.call("process.stop", capture=server)
        lab.close()
    (out / "report.json").write_text(json.dumps({"version": args.version, "checks": rows}, indent=2), encoding="utf-8")
    print(f"{sum(r['passed'] for r in rows)}/{len(rows)} passed · {out / 'report.json'}")


if __name__ == "__main__":
    main()
