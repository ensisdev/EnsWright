package dev.ensisdev.enswright.explorerfixtures;

import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import org.bukkit.Bukkit;
import org.bukkit.Material;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.inventory.InventoryClickEvent;
import org.bukkit.inventory.Inventory;
import org.bukkit.inventory.ItemStack;

/** Harmless: buys, sells at a loss, pays, and gives a daily bonus, all with proper checks. */
public final class FairMarket extends Fixture {
    private final Set<UUID> claimed = new HashSet<>();
    private final Set<Inventory> open = new HashSet<>();

    @Override
    public void onEnable() { super.onEnable(); economy(); }

    @Override
    void run(Player player, String command, String[] args) {
        if (command.equals("bonus")) {
            if (claimed.add(player.getUniqueId())) add(player, 50);
            else player.sendMessage("Come back tomorrow");
        } else if (command.equals("send")) {
            Player target = args.length == 2 ? Bukkit.getPlayerExact(args[0]) : null;
            if (target == null || !args[1].matches("\\d{1,6}") || Integer.parseInt(args[1]) == 0) { player.sendMessage("Usage: /send <player> <amount>"); return; }
            int amount = Integer.parseInt(args[1]);
            if (amount > balance(player.getUniqueId())) { player.sendMessage("Not enough money"); return; }
            add(player, -amount);
            add(target, amount);
        } else {
            Inventory menu = Bukkit.createInventory(null, 9, "Market");
            menu.setItem(3, new ItemStack(Material.DIAMOND));
            menu.setItem(5, new ItemStack(Material.GOLD_NUGGET));
            open.add(menu);
            player.openInventory(menu);
        }
    }

    @EventHandler
    public void click(InventoryClickEvent event) {
        if (!open.contains(event.getInventory())) return;
        event.setCancelled(true);
        Player player = (Player) event.getWhoClicked();
        if (event.getRawSlot() == 3 && balance(player.getUniqueId()) >= 20) {
            add(player, -20);
            player.getInventory().addItem(new ItemStack(Material.DIAMOND));
        } else if (event.getRawSlot() == 5 && player.getInventory().contains(Material.DIAMOND)) {
            player.getInventory().removeItem(new ItemStack(Material.DIAMOND));
            add(player, 15);
        }
    }
}
