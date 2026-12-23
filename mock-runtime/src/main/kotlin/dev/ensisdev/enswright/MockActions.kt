package dev.ensisdev.enswright

import com.google.gson.JsonObject
import org.bukkit.Location
import org.bukkit.Material
import org.bukkit.entity.LivingEntity
import org.bukkit.entity.Player
import org.bukkit.event.block.Action
import org.bukkit.event.inventory.ClickType
import org.bukkit.event.inventory.InventoryAction
import org.bukkit.event.inventory.InventoryClickEvent
import org.bukkit.event.inventory.InventoryType
import org.bukkit.event.player.PlayerCommandPreprocessEvent
import org.bukkit.event.player.PlayerDropItemEvent
import org.bukkit.event.player.PlayerInteractEvent
import org.bukkit.block.BlockFace
import org.bukkit.inventory.EquipmentSlot
import org.bukkit.inventory.ItemStack
import org.mockbukkit.mockbukkit.ServerMock
import org.mockbukkit.mockbukkit.entity.PlayerMock

/**
 * Player actions for the explorer. Listeners and commands are the plugin's real code; vanilla physics are not
 * simulated, except that an uncancelled click moves the item to the cursor as the game would.
 */
class MockActions(private val server: ServerMock) {
    private val errors = mutableListOf<String>()
    var tickMs = 0.0
        private set

    /** A real server logs a plugin's exception and carries on, so each part is guarded separately. */
    private fun guarded(task: () -> Unit) {
        try { task() } catch (stop: VirtualMachineError) {
            if (stop !is StackOverflowError) throw stop
            errors.add(stop.stackTraceToString().take(6000))
        } catch (t: Throwable) { errors.add(t.stackTraceToString().take(6000)) }
    }

    fun ticks(count: Int) {
        val start = System.nanoTime()
        repeat(count) { guarded { server.scheduler.performOneTick() } }
        if (count > 0) tickMs = (System.nanoTime() - start) / 1e6 / count
    }

    fun run(player: Player, params: JsonObject): Any {
        errors.clear()
        val mock = player as PlayerMock
        var ok = true
        var taken = false
        val start = System.nanoTime()
        val ticks = params.number("ticks", 1).also { require(it in 0..100000) }
        val menu = openMenu(mock)
        val held = mock.itemOnCursor.takeUnless { it.type.isAir }?.clone()
        fun near(): Location = mock.location.clone().add(params.number("dx").toDouble(), params.number("dy").toDouble(), params.number("dz").toDouble())
        val item = params.get("item")?.asString?.let { Material.matchMaterial(it) }
        guarded {
            when (val kind = params.text("kind")) {
                "wait" -> {}
                "command" -> {
                    val event = PlayerCommandPreprocessEvent(mock, "/" + params.text("text").removePrefix("/"))
                    server.pluginManager.callEvent(event)
                    ok = !event.isCancelled && server.dispatchCommand(mock, event.message.removePrefix("/"))
                }
                "chat" -> mock.chat(params.text("text"))
                "close" -> mock.closeInventory()
                "click" -> { val done = click(mock, params.number("slot"), params.number("button")); ok = done.first; taken = done.second }
                "teleport" -> {
                    val world = params.get("world")?.asString?.let { server.getWorld(it) } ?: mock.world
                    ok = mock.teleport(Location(world, params.get("x").asDouble, params.get("y").asDouble, params.get("z").asDouble))
                    mock.simulatePlayerMove(mock.location.clone().add(0.1, 0.0, 0.0))
                }
                "move" -> {
                    val far = ticks * 0.2
                    val step = when (params.get("direction")?.asString) {
                        "back" -> Triple(0.0, 0.0, -far); "left" -> Triple(far, 0.0, 0.0); "right" -> Triple(-far, 0.0, 0.0)
                        "jump" -> Triple(0.0, 1.0, 0.0); else -> Triple(0.0, 0.0, far)
                    }
                    mock.simulatePlayerMove(mock.location.clone().add(step.first, step.second, step.third))
                }
                "sneak" -> { mock.simulateSneak(true); mock.simulateSneak(false) }
                "interact" -> {
                    // The item is only lent for the event, so it never counts as something the player earned.
                    val hand = mock.inventory.itemInMainHand.clone()
                    val lent = item?.takeIf { it.isItem }?.let { ItemStack(it) }
                    if (lent != null) mock.inventory.setItemInMainHand(lent)
                    try {
                        server.pluginManager.callEvent(PlayerInteractEvent(mock, Action.RIGHT_CLICK_BLOCK, mock.inventory.itemInMainHand, near().block, BlockFace.UP, EquipmentSlot.HAND))
                    } finally {
                        if (lent != null && mock.inventory.itemInMainHand.type.let { it == lent.type || it.isAir }) mock.inventory.setItemInMainHand(hand)
                    }
                }
                "break" -> { val block = near().block; ok = !block.type.isAir && mock.simulateBlockBreak(block)?.isCancelled == false }
                "place" -> ok = item != null && item.isBlock && !item.isAir && mock.simulateBlockPlace(item, near())?.isCancelled == false
                "drop" -> {
                    val slot = mock.inventory.contents.indexOfFirst { it != null && !it.type.isAir }
                    ok = slot >= 0
                    if (ok) {
                        // MockBukkit has no dropItem, so the event and the item on the ground are made here.
                        val stack = mock.inventory.getItem(slot)!!
                        val count = if (params.get("all")?.asBoolean == true) stack.amount else 1
                        val entity = mock.world.dropItem(mock.location, stack.clone().apply { amount = count })
                        val event = PlayerDropItemEvent(mock, entity)
                        server.pluginManager.callEvent(event)
                        ok = !event.isCancelled
                        if (ok) mock.inventory.setItem(slot, stack.clone().apply { amount = stack.amount - count }.takeIf { it.amount > 0 }) else entity.remove()
                    }
                }
                "attack" -> {
                    val target = mock.world.entities.filterIsInstance<LivingEntity>().filter { it != mock }
                        .minByOrNull { if (it.world == mock.world) it.location.distanceSquared(mock.location) else Double.MAX_VALUE }
                    ok = target != null
                    target?.damage(1.0, mock)
                }
                "die" -> mock.health = 0.0
                "respawn" -> { ok = mock.isDead; if (ok) mock.respawn() }
                "relog" -> { mock.closeInventory(); returnCursor(mock, menu, held); mock.disconnect(); ticks(1); mock.reconnect() }
                else -> throw Unsupported("Unknown explorer action: $kind")
            }
        }
        if (params.text("kind") != "relog") guarded { returnCursor(mock, menu, held) }
        val blocked = (System.nanoTime() - start) / 1e6
        ticks(ticks)
        return mapOf("ok" to ok, "taken" to taken, "errors" to errors.toList(), "mainThreadMs" to blocked)
    }

    private fun openMenu(player: Player): org.bukkit.inventory.Inventory? {
        val top: org.bukkit.inventory.Inventory? = player.openInventory.topInventory
        return top?.takeUnless { it.type == InventoryType.CRAFTING }
    }

    /** The game puts a held stack back into the inventory when a menu closes; MockBukkit just deletes it. */
    private fun returnCursor(player: PlayerMock, menu: org.bukkit.inventory.Inventory?, held: ItemStack?) {
        if (held == null || openMenu(player) === menu && menu != null) return
        player.setItemOnCursor(null)
        player.inventory.addItem(held)
    }

    private fun click(player: PlayerMock, slot: Int, button: Int): Pair<Boolean, Boolean> {
        val view = player.openInventory
        val top: org.bukkit.inventory.Inventory? = view.topInventory
        if (top == null || top.type == InventoryType.CRAFTING || slot !in 0 until top.size) return false to false
        val event = InventoryClickEvent(view, InventoryType.SlotType.CONTAINER, slot,
            if (button == 1) ClickType.RIGHT else ClickType.LEFT, InventoryAction.PICKUP_ALL)
        server.pluginManager.callEvent(event)
        val now: org.bukkit.inventory.Inventory? = player.openInventory.topInventory
        if (event.isCancelled || now !== top) return true to false
        val inside = top.getItem(slot)?.takeUnless { it.type.isAir }?.clone()
        val cursor = player.itemOnCursor.takeUnless { it.type.isAir }?.clone()
        top.setItem(slot, cursor)
        player.setItemOnCursor(inside)
        return true to (inside != null)
    }
}
