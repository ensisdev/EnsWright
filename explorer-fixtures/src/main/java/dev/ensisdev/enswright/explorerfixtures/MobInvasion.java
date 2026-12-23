package dev.ensisdev.enswright.explorerfixtures;

import java.util.ArrayList;
import java.util.List;
import org.bukkit.Bukkit;
import org.bukkit.Material;
import org.bukkit.entity.Entity;
import org.bukkit.entity.EntityType;
import org.bukkit.entity.Player;
import org.bukkit.inventory.ItemStack;
import org.bukkit.scheduler.BukkitRunnable;

/** Harmless: a noisy event that grows for twenty seconds, cleans up, and rewards each player once. */
public final class MobInvasion extends Fixture {
    private final List<Entity> mobs = new ArrayList<>();
    private boolean running;
    private boolean rewarded;

    @Override
    void run(Player player, String command, String[] args) {
        if (args.length == 0 || !args[0].equals("begin")) { player.sendMessage("Usage: /invasion <begin|status>"); return; }
        if (running) { player.sendMessage("Already running"); return; }
        running = true;
        Bukkit.broadcastMessage("The invasion begins!");
        new BukkitRunnable() {
            int waves;

            @Override
            public void run() {
                if (++waves <= 20) {
                    for (int i = 0; i < 6; i++) mobs.add(player.getWorld().spawnEntity(player.getLocation(), EntityType.ZOMBIE));
                    return;
                }
                mobs.forEach(Entity::remove);
                mobs.clear();
                running = false;
                if (!rewarded) player.getInventory().addItem(new ItemStack(Material.GOLD_INGOT, 5));
                rewarded = true;
                cancel();
            }
        }.runTaskTimer(MobInvasion.this, 20, 20);
    }
}
