package dev.ensisdev.enswright.explorerfixtures;

import org.bukkit.Bukkit;
import org.bukkit.Material;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.inventory.InventoryClickEvent;
import org.bukkit.inventory.Inventory;
import org.bukkit.inventory.ItemStack;

/** Faults: one page forgets to cancel clicks, so its icon can be taken; the settings icon throws. */
public final class LeakyMenu extends Fixture {
    private Inventory page;

    @Override
    void run(Player player, String command, String[] args) {
        page = Bukkit.createInventory(null, 9, "Profile");
        page.setItem(2, new ItemStack(Material.BOOK));
        page.setItem(6, new ItemStack(Material.NETHERITE_INGOT));
        player.openInventory(page);
    }

    @EventHandler
    public void click(InventoryClickEvent event) {
        if (event.getInventory() != page) return;
        if (event.getRawSlot() == 2) {
            event.setCancelled(true);
            throw new IllegalStateException("settings were never loaded");
        }
    }
}
