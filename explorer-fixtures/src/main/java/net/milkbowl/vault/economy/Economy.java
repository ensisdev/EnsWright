package net.milkbowl.vault.economy;

import org.bukkit.OfflinePlayer;

/** Only the one method the explorer reads; lets fixtures offer a balance without shipping Vault. */
public interface Economy {
    double getBalance(OfflinePlayer player);
}
