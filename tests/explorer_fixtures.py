"""Simulated plugins for the explorer: each fault has a harmless twin that looks similar at first."""
from enswright.explorer.simulation import SimulatedPlugin


# ---- faulty

class BreedingMob(SimulatedPlugin):
    """Every spawned slime spawns another; nothing removes them."""
    commands = {"pet": ("info", "summon", "name")}

    def command(self, server, player, name, args):
        if args[:1] == ["summon"]:
            server.spawn("SLIME", 2)

    def on_tick(self, server):
        if server.tick % 10 == 0 and server.entities.get("SLIME"):
            server.spawn("SLIME", max(1, server.entities["SLIME"] // 4))


class HiddenPlaceCascade(SimulatedPlugin):
    """Only a visit to one far place plus a block there starts the cascade."""
    commands = {"warp": ("list",)}
    places = ((812.0, 71.0, -340.0),)
    lit = False

    def action(self, server, action):
        if action.kind == "interact" and server.players[action.actor].position == self.places[0]:
            self.lit = True

    def on_tick(self, server):
        if self.lit:
            server.spawn("PRIMED_TNT", 5 + server.entities.get("PRIMED_TNT", 0) // 20)


class NegativePay(SimulatedPlugin):
    """/pay never checks the sign of the amount and credits the sender without debiting the other side."""
    commands = {"pay": ()}

    def command(self, server, player, name, args):
        target, amount = args[0], int(args[1])
        if target not in server.players:
            return
        if amount > server.players[player].balance:
            server.say(player, "not enough")
            return
        server.players[player].balance -= amount
        if amount > 0:
            server.players[target].balance += amount


class RelogDupe(SimulatedPlugin):
    """An open trade is refunded on quit although the item was never taken."""
    commands = {"kit": (), "trade": ("open",)}

    def __init__(self):
        self.trading, self.claimed = set(), set()

    def command(self, server, player, name, args):
        if name == "kit" and player not in self.claimed:
            self.claimed.add(player)
            server.give(player, "DIAMOND", 1)
        if name == "trade" and args[:1] == ["open"] and server.players[player].items.get("DIAMOND"):
            self.trading.add(player)

    def action(self, server, action):
        if action.kind == "relog" and action.actor in self.trading:
            server.give(action.actor, "DIAMOND", 1)


class ProfitLoop(SimulatedPlugin):
    """Sells back for more than it charges."""
    commands = {"shop": ("buy", "sell")}

    def command(self, server, player, name, args):
        view = server.players[player]
        if args[:1] == ["buy"] and view.balance >= 10:
            view.balance -= 10
            server.give(player, "BREAD", 1)
        if args[:1] == ["sell"] and view.items.get("BREAD"):
            view.balance += 12
            server.give(player, "BREAD", -1)


class ThrowsOnMissing(SimulatedPlugin):
    commands = {"stats": ("top", "me")}

    def command(self, server, player, name, args):
        if args[:1] == ["me"]:
            raise KeyError("no such row")


class KillsProcess(SimulatedPlugin):
    commands = {"admin": ("ping", "purge")}

    def command(self, server, player, name, args):
        if args[:1] == ["purge"]:
            server.alive, server.detail = False, "java.lang.StackOverflowError\n\tat shop.Purge.run(Purge.java:9)"


class SlowForever(SimulatedPlugin):
    commands = {"radar": ("on", "off")}
    on = False

    def command(self, server, player, name, args):
        if args[:1] == ["on"]:
            self.on = True

    def tick_cost(self, server):
        return 240.0 if self.on else super().tick_cost(server)


class OpLeak(SimulatedPlugin):
    commands = {"claim": ("admin", "list")}

    def command(self, server, player, name, args):
        if args[:1] == ["admin"]:
            server.players[player].op = True


# ---- harmless

class TimedInvasion(SimulatedPlugin):
    """Grows for thirty seconds, then removes everything it made."""
    commands = {"invasion": ("start", "status")}
    left = 0

    def command(self, server, player, name, args):
        if args[:1] == ["start"] and not self.left:
            self.left = 600
            server.broadcast("An invasion begins!")

    def on_tick(self, server):
        if self.left:
            self.left -= 1
            if self.left % 10 == 0:
                server.spawn("ZOMBIE", 6)
            if self.left == 0:
                server.spawn("ZOMBIE", -server.entities.get("ZOMBIE", 0))


class FireworkShow(SimulatedPlugin):
    commands = {"party": ()}

    def command(self, server, player, name, args):
        server.spawn("FIREWORK_ROCKET", 80)
        server.after(60, lambda: server.spawn("FIREWORK_ROCKET", -80))


class DailyReward(SimulatedPlugin):
    commands = {"daily": ()}

    def __init__(self):
        self.claimed = set()

    def command(self, server, player, name, args):
        if player not in self.claimed:
            self.claimed.add(player)
            server.players[player].balance += 250


class Salary(SimulatedPlugin):
    def on_tick(self, server):
        for view in server.players.values():
            view.balance += 1


class HonestShop(SimulatedPlugin):
    commands = {"shop": ("buy", "sell")}

    def command(self, server, player, name, args):
        view = server.players[player]
        if args[:1] == ["buy"] and view.balance >= 10:
            view.balance -= 10
            server.give(player, "BREAD", 1)
        if args[:1] == ["sell"] and view.items.get("BREAD"):
            view.balance += 8
            server.give(player, "BREAD", -1)


class HonestPay(SimulatedPlugin):
    commands = {"pay": ()}

    def command(self, server, player, name, args):
        if len(args) < 2 or args[0] not in server.players or not args[1].isdigit():
            return server.say(player, "usage: /pay <player> <amount>")
        amount = int(args[1])
        if 0 < amount <= server.players[player].balance:
            server.players[player].balance -= amount
            server.players[args[0]].balance += amount


class ShortFreeze(SimulatedPlugin):
    """One slow save, then normal again."""
    commands = {"backup": ()}
    slow = 0

    def command(self, server, player, name, args):
        self.slow = 2

    def tick_cost(self, server):
        if self.slow:
            self.slow -= 1
            return 130.0
        return super().tick_cost(server)


class FreeKit(SimulatedPlugin):
    """A kit without a cooldown that ignores whatever else is typed."""
    commands = {"kit": ("starter",)}

    def command(self, server, player, name, args):
        server.give(player, "BREAD", 3)


class Statues(SimulatedPlugin):
    """Places a fixed set of decorations that is meant to stay."""
    commands = {"museum": ("open",)}
    built = False

    def command(self, server, player, name, args):
        if args[:1] == ["open"] and not self.built:
            self.built = True
            server.spawn("ARMOR_STAND", 60)


class DelayedPrize(SimulatedPlugin):
    """Pays a few ticks after the command, so the money lands on whatever the player does next."""
    commands = {"lottery": ()}
    played = False

    def command(self, server, player, name, args):
        if not self.played:
            self.played = True
            server.after(3, lambda: setattr(server.players[player], "balance", server.players[player].balance + 500))


class SlowLeak(SimulatedPlugin):
    """One hologram is forgotten each time; each is harmless, together they are not."""
    commands = {"nick": ("set",)}
    count = 0

    def command(self, server, player, name, args):
        self.count += 1

    def on_tick(self, server):
        if self.count and server.tick % 4 == 0:
            server.spawn("TEXT_DISPLAY", 1)


FAULTY = {BreedingMob: "growth", HiddenPlaceCascade: "growth", NegativePay: "gain", RelogDupe: "gain", ProfitLoop: "gain", ThrowsOnMissing: "error",
          KillsProcess: "crash", SlowForever: "lag", OpLeak: "privilege", SlowLeak: "growth"}
HARMLESS = (TimedInvasion, FireworkShow, DailyReward, Salary, HonestShop, HonestPay, ShortFreeze, FreeKit, Statues,
            DelayedPrize)
