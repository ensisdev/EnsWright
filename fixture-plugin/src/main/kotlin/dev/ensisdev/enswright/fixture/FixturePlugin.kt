package dev.ensisdev.enswright.fixture

import org.bukkit.Bukkit
import org.bukkit.Material
import org.bukkit.command.Command
import org.bukkit.command.CommandSender
import org.bukkit.entity.Player
import org.bukkit.event.EventHandler
import org.bukkit.event.Listener
import org.bukkit.event.inventory.InventoryClickEvent
import org.bukkit.event.inventory.InventoryCloseEvent
import org.bukkit.plugin.java.JavaPlugin

class FixturePlugin : JavaPlugin(), Listener {
    override fun onEnable() { server.pluginManager.registerEvents(this, this) }
    override fun onCommand(sender: CommandSender, command: Command, label: String, args: Array<out String>): Boolean {
        if (sender !is Player) return false
        if (command.name == "labhud") {
            sender.showTitle(net.kyori.adventure.title.Title.title(
                net.kyori.adventure.text.Component.text("EnsWright Title"), net.kyori.adventure.text.Component.text("Observed subtitle")))
            sender.sendActionBar(net.kyori.adventure.text.Component.text("EnsWright ActionBar"))
            sender.showBossBar(net.kyori.adventure.bossbar.BossBar.bossBar(net.kyori.adventure.text.Component.text("EnsWright BossBar"),
                0.5f, net.kyori.adventure.bossbar.BossBar.Color.PURPLE, net.kyori.adventure.bossbar.BossBar.Overlay.PROGRESS))
            sender.playSound(sender.location, org.bukkit.Sound.BLOCK_NOTE_BLOCK_PLING, 1f, 1f)
            sender.spawnParticle(org.bukkit.Particle.FLAME, sender.location.add(0.0, 1.0, 0.0), 3)
            return true
        }
        val inventory = Bukkit.createInventory(null, 27, "EnsWright Market")
        val item = org.bukkit.inventory.ItemStack(Material.DIAMOND_SWORD)
        item.itemMeta = item.itemMeta.apply {
            setDisplayName("Special Sword")
            lore = listOf("Price: 1000", "Click to purchase")
        }
        inventory.setItem(13, item)
        sender.openInventory(inventory)
        return true
    }
    @EventHandler fun click(event: InventoryClickEvent) {
        if (event.view.title != "EnsWright Market") return
        event.isCancelled = true
        if (event.rawSlot == 13) {
            event.whoClicked.sendMessage("Purchase accepted")
            event.whoClicked.inventory.addItem(org.bukkit.inventory.ItemStack(Material.DIAMOND_SWORD))
        }
    }
    @EventHandler fun close(event: InventoryCloseEvent) {
        if (event.view.title == "EnsWright Market") event.player.sendMessage("Market closed")
    }
}
