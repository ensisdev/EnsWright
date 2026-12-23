package dev.ensisdev.enswright.explorerfixtures;

import org.bukkit.Location;
import org.bukkit.Material;
import org.bukkit.entity.EntityType;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.player.PlayerInteractEvent;

/** Fault: a hidden altar (its place is in config.yml) calls a swarm in which every bat brings another. */
public final class BrokenAltar extends Fixture {
    private boolean awake;

    @EventHandler
    public void use(PlayerInteractEvent event) {
        Location at = event.getPlayer().getLocation();
        double dx = at.getX() - getConfig().getInt("altar.x"), dz = at.getZ() - getConfig().getInt("altar.z");
        if (awake || event.getItem() == null || event.getItem().getType() != Material.BLAZE_ROD || dx * dx + dz * dz > 16) return;
        awake = true;
        at.getWorld().spawnEntity(at, EntityType.BAT);
        getServer().getScheduler().runTaskTimer(this, () -> {
            long bats = at.getWorld().getEntities().stream().filter(e -> e.getType() == EntityType.BAT).count();
            for (int i = 0; i < Math.min(bats, 200); i++) at.getWorld().spawnEntity(at, EntityType.BAT);
        }, 20, 20);
    }

    @Override
    void run(Player player, String command, String[] args) {
        player.sendMessage("The altar sleeps somewhere far away.");
    }
}
