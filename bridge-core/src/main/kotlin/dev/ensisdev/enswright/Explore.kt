package dev.ensisdev.enswright

import com.google.gson.JsonObject
import org.bukkit.Bukkit
import org.bukkit.OfflinePlayer
import org.bukkit.entity.Item
import org.bukkit.entity.Player
import org.bukkit.event.inventory.InventoryType

/** One cheap snapshot per explorer step. Reads only public API; fields the server cannot give stay null. */
class Explore(private val engine: Engine, private val backend: Backend) {
    private var lastTick = 0

    fun handle(method: String, params: JsonObject): Any? = when (method) {
        "explore.observe" -> observe()
        "explore.suggest" -> suggest(engine.player(params), params.text("line"))
        "explore.act" -> backend.act(engine.player(params), params)
        "explore.prepare" -> prepare(engine.player(params), params)
        else -> throw Unsupported("Unknown operation: $method")
    }

    private fun observe(): Any {
        val tick = backend.tick()
        val passed = (tick - lastTick).coerceIn(1, 100)
        lastTick = tick
        val entities = sortedMapOf<String, Int>()
        val ground = sortedMapOf<String, Int>()
        for (world in Bukkit.getWorlds()) for (entity in world.entities) {
            if (entity is Player) continue
            entities.merge(entity.type.name, 1, Int::plus)
            if (entity is Item) ground.merge(entity.itemStack.type.name, entity.itemStack.amount, Int::plus)
        }
        return mapOf("tick" to tick, "tickMs" to backend.tickMs(tick, passed), "entities" to entities, "ground" to ground,
            "players" to Bukkit.getOnlinePlayers().associate { it.name to view(it) })
    }

    private fun view(player: Player): Any {
        val items = sortedMapOf<String, Int>()
        val held = sequenceOf(player.inventory.contents.asSequence(), player.enderChest.contents.asSequence(), sequenceOf(player.itemOnCursor)).flatten()
        for (stack in held) if (stack != null && !stack.type.isAir) items.merge(stack.type.name, stack.amount, Int::plus)
        // MockBukkit returns null here while no menu is open, in spite of the annotation.
        val top: org.bukkit.inventory.Inventory? = player.openInventory.topInventory
        val menu = if (top == null || top.type == InventoryType.CRAFTING || top.type == InventoryType.CREATIVE) null else engine.inventory(player)
        val at = player.location
        return mapOf("health" to player.health, "dead" to player.isDead, "op" to player.isOp, "gameMode" to player.gameMode.name, "items" to items,
            "balance" to balance(player), "menu" to menu, "world" to at.world?.name, "x" to at.x, "y" to at.y, "z" to at.z)
    }

    /** Vault is optional, so its economy is reached by name; both old and new method shapes are tried. */
    private fun balance(player: Player): Double? {
        val service = Bukkit.getServicesManager().knownServices.firstOrNull { it.name == "net.milkbowl.vault.economy.Economy" } ?: return null
        val provider = Bukkit.getServicesManager().getRegistration(service)?.provider ?: return null
        for ((type, value) in listOf(OfflinePlayer::class.java to player, String::class.java to player.name)) try {
            return (service.getMethod("getBalance", type).invoke(provider, value) as Number).toDouble().takeIf { it.isFinite() } ?: 1e300
        } catch (_: NoSuchMethodException) {
        }
        return null
    }

    private fun suggest(player: Player, line: String): List<String> {
        val name = line.trimStart('/').substringBefore(' ')
        val command = Bukkit.getServer().commandMap.getCommand(name) ?: return emptyList()
        val arguments = line.trimStart('/').substringAfter(' ', "").split(' ').toTypedArray()
        return command.tabComplete(player, name, arguments).take(100)
    }

    /** Puts a player where, or holding what, an experiment needs. The caller records it as help from the harness. */
    private fun prepare(player: Player, params: JsonObject): Any {
        params.get("item")?.asString?.let { name ->
            val material = org.bukkit.Material.matchMaterial(name) ?: throw IllegalArgumentException("Unknown item: $name")
            require(material.isItem && !material.isAir) { "Not an item: $name" }
            player.inventory.setItemInMainHand(org.bukkit.inventory.ItemStack(material))
        }
        if (params.get("kill")?.asBoolean == true) player.health = 0.0
        return true
    }
}
