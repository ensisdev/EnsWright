package dev.ensisdev.enswright.explorerfixtures;

import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import org.bukkit.Material;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.player.PlayerQuitEvent;
import org.bukkit.inventory.ItemStack;

/** Fault: quitting during a trade refunds an offer that was never taken out of the inventory. */
public final class RefundTrade extends Fixture {
    private final Set<UUID> starters = new HashSet<>();
    private final Set<UUID> trading = new HashSet<>();

    @Override
    void run(Player player, String command, String[] args) {
        if (command.equals("starter")) {
            if (starters.add(player.getUniqueId())) player.getInventory().addItem(new ItemStack(Material.EMERALD, 4));
            else player.sendMessage("You already had your starter pack");
        } else if (args.length > 0 && args[0].equals("offer")) {
            if (!player.getInventory().contains(Material.EMERALD)) player.sendMessage("You have nothing to offer");
            else { trading.add(player.getUniqueId()); player.sendMessage("Waiting for a partner"); }
        } else player.sendMessage("Usage: /trade <offer|cancel>");
    }

    @EventHandler
    public void quit(PlayerQuitEvent event) {
        if (trading.contains(event.getPlayer().getUniqueId())) event.getPlayer().getInventory().addItem(new ItemStack(Material.EMERALD));
    }
}
