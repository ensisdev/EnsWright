package dev.ensisdev.enswright

import com.google.gson.JsonParser
import org.mockbukkit.mockbukkit.MockBukkit
import org.mockbukkit.mockbukkit.entity.PlayerMock
import org.bukkit.entity.Player
import org.bukkit.event.inventory.ClickType
import org.bukkit.event.inventory.InventoryAction
import org.bukkit.event.inventory.InventoryClickEvent
import org.bukkit.event.inventory.InventoryType
import java.io.File

fun main() {
    // Reserve original stdout for RPC; arbitrary plugin println calls become stderr logs.
    val protocol = System.out
    System.setOut(System.err)
    val server = MockBukkit.mock()
    val journal = Journal()
    val anchor = MockBukkit.createMockPlugin()
    server.pluginManager.registerEvents(Observer(journal), anchor)
    val actions = MockActions(server)
    val backend = object : Backend {
        override val name = "mock"
        override fun create(name: String): Player {
            require(name.matches(Regex("[A-Za-z0-9_]{1,16}"))) { "Invalid player name" }
            require(server.getPlayerExact(name) == null) { "Player already exists" }
            return server.addPlayer(name)
        }
        override fun load(path: String) = MockBukkit.loadJar(File(path)).also {
            server.pluginManager.enablePlugin(it)
            check(it.isEnabled) { "Plugin failed to enable: ${it.name}" }
        }
        override fun advance(ticks: Int): Any { server.scheduler.performTicks(ticks.toLong()); return mapOf("tick" to server.scheduler.currentTick) }
        override fun act(player: Player, params: com.google.gson.JsonObject) = actions.run(player, params)
        override fun tick(): Int = server.scheduler.currentTick.toInt()
        override fun tickMs(tick: Int, count: Int): Double? = actions.tickMs
        override fun messages(player: Player): Any {
            val messages = mutableListOf<String>()
            repeat(1000) { val message = (player as PlayerMock).nextMessage() ?: return messages; messages.add(message) }
            return messages
        }
        override fun click(player: Player, slot: Int, button: Int, action: String): Any {
            require(action == "PICKUP") { "Mock click only supports PICKUP; use real client for vanilla mechanics" }
            require(button in 0..1)
            require(slot in 0 until player.openInventory.countSlots()) { "Slot outside open view" }
            val event = InventoryClickEvent(player.openInventory, InventoryType.SlotType.CONTAINER, slot,
                if (button == 0) ClickType.LEFT else ClickType.RIGHT, InventoryAction.PICKUP_ALL)
            server.pluginManager.callEvent(event)
            return mapOf("cancelled" to event.isCancelled, "fidelity" to "event-dispatch-only")
        }
    }
    val engine = Engine(backend, journal, anchor)
    try {
        generateSequence(::readLine).forEach { line ->
            if (line.length > 1_048_576) return@forEach
            val output = try {
                val request = JsonParser.parseString(line).asJsonObject
                response(request, engine::handle)
            } catch (t: Throwable) {
                gson.toJson(mapOf("id" to null, "ok" to false, "error" to mapOf("code" to "INVALID_REQUEST", "message" to t.toString())))
            }
            protocol.println("@enswright $output")
            protocol.flush()
        }
    } finally { engine.close(); MockBukkit.unmock() }
}
