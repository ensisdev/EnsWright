package dev.ensisdev.enswright.explorerfixtures;

import org.bukkit.entity.Player;

/** Fault: every use adds another scan that never ends and blocks the main thread each tick. */
public final class HeavyScan extends Fixture {
    @Override
    void run(Player player, String command, String[] args) {
        if (args.length == 0 || !args[0].equals("start")) { player.sendMessage("Usage: /scan <start|status>"); return; }
        getServer().getScheduler().runTaskTimer(this, () -> {
            try { Thread.sleep(130); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        }, 1, 1);
    }
}
