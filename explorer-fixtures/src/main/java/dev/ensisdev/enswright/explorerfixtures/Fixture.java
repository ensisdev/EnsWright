package dev.ensisdev.enswright.explorerfixtures;

import java.util.HashMap;
import java.util.Map;
import java.util.UUID;
import net.milkbowl.vault.economy.Economy;
import org.bukkit.Bukkit;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;
import org.bukkit.event.Listener;
import org.bukkit.plugin.ServicePriority;
import org.bukkit.plugin.java.JavaPlugin;

/** Shared plumbing of the laboratory plugins. Every fault below is deliberate. */
abstract class Fixture extends JavaPlugin implements Listener {
    final Map<UUID, Double> money = new HashMap<>();

    @Override
    public void onEnable() {
        saveDefaultConfig();
        getServer().getPluginManager().registerEvents(this, this);
    }

    void economy() {
        Bukkit.getServicesManager().register(Economy.class, player -> balance(player.getUniqueId()), this, ServicePriority.Normal);
    }

    double balance(UUID id) {
        return money.getOrDefault(id, 100.0);
    }

    void add(Player player, double amount) {
        money.put(player.getUniqueId(), balance(player.getUniqueId()) + amount);
    }

    abstract void run(Player player, String command, String[] args);

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (sender instanceof Player player) run(player, command.getName(), args);
        return true;
    }
}
