package dev.ensisdev.enswright.explorerfixtures;

import org.bukkit.Bukkit;
import org.bukkit.entity.Player;

/** Fault: a transfer accepts a negative amount and only debits the sender. */
public final class OpenBank extends Fixture {
    @Override
    public void onEnable() { super.onEnable(); economy(); }

    @Override
    void run(Player player, String command, String[] args) {
        Player target = args.length == 2 ? Bukkit.getPlayerExact(args[0]) : null;
        if (target == null) { player.sendMessage("Usage: /wire <player> <amount>"); return; }
        double amount;
        try { amount = Integer.parseInt(args[1]); } catch (NumberFormatException e) { player.sendMessage("Not a number"); return; }
        if (amount > balance(player.getUniqueId())) { player.sendMessage("Not enough money"); return; }
        add(player, -amount);
        if (amount > 0) add(target, amount);
        player.sendMessage("Sent " + amount);
    }
}
