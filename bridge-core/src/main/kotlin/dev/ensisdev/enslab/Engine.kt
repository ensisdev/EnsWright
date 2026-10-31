package dev.ensisdev.enslab

import com.google.gson.JsonObject
import net.kyori.adventure.text.serializer.gson.GsonComponentSerializer
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer
import org.bukkit.Bukkit
import org.bukkit.Material
import org.bukkit.entity.Player
import org.bukkit.event.Listener
import org.bukkit.event.EventHandler
import org.bukkit.event.EventPriority
import org.bukkit.event.inventory.InventoryClickEvent
import org.bukkit.event.inventory.InventoryCloseEvent
import org.bukkit.event.inventory.InventoryOpenEvent
import org.bukkit.event.player.PlayerJoinEvent
import org.bukkit.event.player.PlayerQuitEvent
import org.bukkit.event.player.PlayerCommandPreprocessEvent
import org.bukkit.event.block.BlockBreakEvent
import org.bukkit.event.block.BlockPlaceEvent
import org.bukkit.inventory.ItemStack
import org.bukkit.plugin.Plugin
import java.lang.management.ManagementFactory

interface Backend {
    val name: String
    fun create(name: String): Player = throw Unsupported("Real players must join using a client or protocol bot")
    fun load(path: String): Plugin = throw Unsupported("Install plugins before starting Paper; hot loading is not supported")
    fun advance(ticks: Int): Any = throw Unsupported("Real Paper uses real time; use polling instead")
    fun messages(player: Player): Any = throw Unsupported("Observe received messages through the client bridge")
    fun click(player: Player, slot: Int, button: Int, action: String): Any =
        throw Unsupported("Use the real client for inventory clicks; server-side synthetic clicks would omit vanilla handling")
    fun close(player: Player) { player.closeInventory() }
}

class Engine(val backend: Backend, val journal: Journal, val owner: Plugin? = null) {
    private val objects = Objects()
    private var recording: jdk.jfr.Recording? = null
    private var recordingPath: java.nio.file.Path? = null
    private var recordingSequence = 0

    fun close() {
        recording?.let { current ->
            if (current.state == jdk.jfr.RecordingState.RUNNING) current.stop()
            recordingPath?.let { current.dump(it) }
            current.close()
        }
        recording = null
    }
    private val permissions = mutableMapOf<String, org.bukkit.permissions.PermissionAttachment>()
    private val plain = PlainTextComponentSerializer.plainText()
    private val component = GsonComponentSerializer.gson()
    private var tick = 0L
    private var lastTickNs = System.nanoTime()
    private val tickIntervals = ArrayDeque<Double>()

    fun observeTick() {
        val now = System.nanoTime()
        if (tick > 0) {
            if (tickIntervals.size == 1200) tickIntervals.removeFirst()
            tickIntervals.addLast((now - lastTickNs) / 1_000_000.0)
        }
        tick++
        lastTickNs = now
    }

    fun capabilities(): Any = mapOf("schema" to "enslab.rpc/v1", "backend" to backend.name,
        "serverVersion" to Bukkit.getVersion(), "operations" to listOf(
            "capabilities", "discover", "scenario.begin", "player.list", "player.state", "player.command",
            "player.permission", "player.op", "player.teleport", "player.give", "inventory.snapshot", "inventory.close",
            "console.command", "world.block.get", "world.block.set", "world.entities", "world.entity.spawn",
            "events", "metrics", "report", "debug.threads", "profiler.jfr.start", "profiler.jfr.stop", "object.get", "object.methods", "object.invoke", "object.construct", "object.static", "object.elements", "object.release") + if (backend.name == "mock") listOf(
            "player.create", "plugin.load", "time.advance", "player.messages", "inventory.click") else emptyList(),
        "limits" to listOf("No universal API emulation", "Synthetic mock click dispatches events; it does not implement vanilla item movement",
            "Tick interval is wall time between scheduler observations, not MSPT", "No arbitrary world snapshot or deterministic real-thread replay"))

    fun player(params: JsonObject): Player = Bukkit.getPlayerExact(params.text("player"))
        ?: throw IllegalArgumentException("Player is not online: ${params.text("player")}")

    fun item(stack: ItemStack?, slot: Int): Map<String, Any?>? {
        if (stack == null || stack.type.isAir) return null
        val meta = stack.itemMeta
        return mapOf("slot" to slot, "material" to stack.type.name, "amount" to stack.amount,
            "name" to meta?.displayName()?.let(plain::serialize),
            "nameComponent" to meta?.displayName()?.let(component::serialize),
            "lore" to meta?.lore()?.map(plain::serialize),
            "loreComponents" to meta?.lore()?.map(component::serialize),
            "customModelData" to if (meta?.hasCustomModelData() == true) meta.customModelData else null,
            "enchantments" to stack.enchantments.entries.associate { it.key.key.toString() to it.value },
            "pdcKeys" to meta?.persistentDataContainer?.keys?.map { it.toString() })
    }

    fun inventory(player: Player): Any {
        val view = player.openInventory
        return mapOf("title" to view.title, "type" to view.topInventory.type.name,
            "size" to view.topInventory.size, "items" to view.topInventory.contents.mapIndexedNotNull { i, s -> item(s, i) },
            "playerItems" to player.inventory.contents.mapIndexedNotNull { i, s -> item(s, i) },
            "cursor" to item(player.itemOnCursor, -1), "source" to backend.name)
    }

    fun handle(method: String, params: JsonObject): Any? {
        val start = System.nanoTime()
        try {
            val result: Any? = when (method) {
                "capabilities" -> capabilities()
                "scenario.begin" -> { journal.scenario = params.text("name"); mapOf("scenario" to journal.scenario) }
                "discover" -> mapOf(
                    "plugins" to Bukkit.getPluginManager().plugins.map { mapOf("name" to it.name,
                        "version" to it.description.version, "enabled" to it.isEnabled,
                        "commands" to it.description.commands, "permissions" to it.description.permissions.map { p -> p.name }) },
                    "commands" to Bukkit.getServer().commandMap.knownCommands.entries.take(5000).map { (name, cmd) ->
                        mapOf("name" to name, "class" to cmd.javaClass.name, "description" to cmd.description,
                            "permission" to cmd.permission, "aliases" to cmd.aliases) },
                    "listeners" to org.bukkit.event.HandlerList.getHandlerLists().flatMap { it.registeredListeners.toList() }
                        .map { mapOf("plugin" to it.plugin.name, "listener" to it.listener.javaClass.name, "priority" to it.priority.name) }.distinct(),
                    "tasks" to Bukkit.getScheduler().pendingTasks.map { mapOf("id" to it.taskId, "plugin" to it.owner.name, "sync" to it.isSync) })
                "plugin.load" -> backend.load(params.text("path")).let { mapOf("name" to it.name, "enabled" to it.isEnabled) }
                "player.create" -> backend.create(params.text("name")).let { mapOf("name" to it.name, "uuid" to it.uniqueId.toString()) }
                "player.list" -> Bukkit.getOnlinePlayers().map { mapOf("name" to it.name, "uuid" to it.uniqueId.toString()) }
                "player.state" -> player(params).let { mapOf("name" to it.name, "health" to it.health,
                    "world" to it.world.name, "x" to it.location.x, "y" to it.location.y, "z" to it.location.z,
                    "op" to it.isOp, "gameMode" to it.gameMode.name) }
                "player.command" -> Bukkit.dispatchCommand(player(params), params.text("command").removePrefix("/"))
                "console.command" -> Bukkit.dispatchCommand(Bukkit.getConsoleSender(), params.text("command").removePrefix("/"))
                "player.messages" -> backend.messages(player(params))
                "player.op" -> { player(params).isOp = params.get("value")?.asBoolean ?: false; true }
                "player.permission" -> {
                    val p = player(params)
                    val plugin = owner ?: Bukkit.getPluginManager().plugins.firstOrNull() ?: throw IllegalArgumentException("Load a plugin first")
                    val attachment = permissions.getOrPut(p.uniqueId.toString()) { p.addAttachment(plugin) }
                    attachment.setPermission(params.text("permission"), params.get("value")?.asBoolean ?: true)
                    p.recalculatePermissions()
                    true
                }
                "player.teleport" -> {
                    val p = player(params)
                    val world = params.get("world")?.asString?.let { Bukkit.getWorld(it) } ?: p.world
                    p.teleport(org.bukkit.Location(world, params.get("x").asDouble, params.get("y").asDouble, params.get("z").asDouble))
                }
                "player.give" -> player(params).inventory.addItem(ItemStack(Material.valueOf(params.text("material")),
                    params.number("amount", 1).also { require(it in 1..64) })).values.map { item(it, -1) }
                "inventory.snapshot" -> inventory(player(params))
                "inventory.close" -> { backend.close(player(params)); true }
                "inventory.click" -> backend.click(player(params), params.number("slot"), params.number("button"), params.get("action")?.asString ?: "PICKUP")
                "time.advance" -> backend.advance(params.number("ticks").also { require(it in 0..100000) })
                "world.block.get", "world.block.set" -> {
                    val world = Bukkit.getWorld(params.text("world")) ?: throw IllegalArgumentException("Unknown world")
                    val block = world.getBlockAt(params.number("x"), params.number("y"), params.number("z"))
                    if (method.endsWith("set")) block.type = Material.valueOf(params.text("material"))
                    mapOf("material" to block.type.name, "data" to block.blockData.asString)
                }
                "world.entities" -> (Bukkit.getWorld(params.text("world")) ?: throw IllegalArgumentException("Unknown world")).entities.take(1000)
                    .map { mapOf("uuid" to it.uniqueId.toString(), "type" to it.type.name, "x" to it.location.x, "y" to it.location.y, "z" to it.location.z) }
                "world.entity.spawn" -> {
                    val world = Bukkit.getWorld(params.text("world")) ?: throw IllegalArgumentException("Unknown world")
                    val entity = world.spawnEntity(org.bukkit.Location(world, params.get("x").asDouble, params.get("y").asDouble,
                        params.get("z").asDouble), org.bukkit.entity.EntityType.valueOf(params.text("type")))
                    mapOf("uuid" to entity.uniqueId.toString())
                }
                "events" -> journal.read(params.get("after")?.asLong ?: 0)
                "metrics" -> metrics()
                "profiler.jfr.start" -> {
                    require(recording == null) { "A recording is already active; stop it first" }
                    val seconds = params.number("duration_seconds", 30).also { require(it in 1..3600) }
                    val file = java.nio.file.Path.of("enslab-recording-${++recordingSequence}.jfr").toAbsolutePath()
                    val current = jdk.jfr.Recording(jdk.jfr.Configuration.getConfiguration("profile"))
                    current.name = "EnsLab"
                    current.maxSize = 128L * 1024 * 1024
                    current.duration = java.time.Duration.ofSeconds(seconds.toLong())
                    current.start()
                    recording = current; recordingPath = file
                    mapOf("path" to file.toString(), "recordingId" to current.id, "complete" to false)
                }
                "profiler.jfr.stop" -> {
                    val file = recordingPath ?: throw IllegalArgumentException("No active recording")
                    require(recording != null) { "No active recording" }
                    close()
                    mapOf("path" to file.toString(), "complete" to true)
                }
                "debug.threads" -> java.lang.management.ManagementFactory.getThreadMXBean().dumpAllThreads(false, false).map { info ->
                    mapOf("id" to info.threadId, "name" to info.threadName, "state" to info.threadState.name,
                        "stack" to info.stackTrace.take(100).map { it.toString() })
                }
                "report" -> mapOf("backend" to backend.name, "capabilities" to capabilities(), "journal" to journal.read(), "metrics" to metrics(),
                    "players" to Bukkit.getOnlinePlayers().map { p ->
                        try { mapOf("name" to p.name, "inventory" to inventory(p)) }
                        catch (t: Throwable) { mapOf("name" to p.name, "snapshotError" to t.toString()) }
                    })
                else -> if (method.startsWith("object.")) objects.handle(method, params) else throw Unsupported("Unknown operation: $method")
            }
            if (method !in setOf("events", "metrics", "report", "capabilities")) journal.add("operation", mapOf(
                "method" to method, "params" to params, "elapsedNs" to System.nanoTime() - start))
            return result
        } catch (t: Throwable) {
            journal.add("operation.error", mapOf("method" to method, "message" to t.toString()))
            if (t.javaClass.simpleName == "UnimplementedOperationException") throw Unsupported(t.toString())
            throw t
        }
    }

    fun metrics(): Any {
        val runtime = Runtime.getRuntime()
        val sorted = tickIntervals.sorted()
        fun percentile(p: Double): Double? = sorted.getOrNull(((sorted.size - 1) * p).toInt().coerceAtLeast(0))
        return mapOf("heapUsedBytes" to runtime.totalMemory() - runtime.freeMemory(), "heapMaxBytes" to runtime.maxMemory(),
            "threadCount" to ManagementFactory.getThreadMXBean().threadCount, "observedTicks" to tick,
            "tickIntervalMs" to mapOf("p50" to percentile(.5), "p95" to percentile(.95), "p99" to percentile(.99)),
            "gc" to ManagementFactory.getGarbageCollectorMXBeans().map { mapOf("name" to it.name, "count" to it.collectionCount, "timeMs" to it.collectionTime) })
    }
}

class Observer(private val journal: Journal) : Listener {
    @EventHandler(priority = EventPriority.MONITOR) fun open(e: InventoryOpenEvent) =
        journal.add("inventory.open", mapOf("player" to e.player.name, "title" to e.view.title, "cancelled" to e.isCancelled))
    @EventHandler(priority = EventPriority.MONITOR) fun close(e: InventoryCloseEvent) =
        journal.add("inventory.close", mapOf("player" to e.player.name, "title" to e.view.title))
    @EventHandler(priority = EventPriority.MONITOR) fun click(e: InventoryClickEvent) =
        journal.add("inventory.click", mapOf("player" to e.whoClicked.name, "slot" to e.rawSlot, "click" to e.click.name, "cancelled" to e.isCancelled))
    @EventHandler(priority = EventPriority.MONITOR) fun join(e: PlayerJoinEvent) = journal.add("player.join", e.player.name)
    @EventHandler(priority = EventPriority.MONITOR) fun quit(e: PlayerQuitEvent) = journal.add("player.quit", e.player.name)
    @EventHandler(priority = EventPriority.MONITOR) fun command(e: PlayerCommandPreprocessEvent) =
        journal.add("player.command", mapOf("player" to e.player.name, "command" to e.message, "cancelled" to e.isCancelled))
    @EventHandler(priority = EventPriority.MONITOR) fun breakBlock(e: BlockBreakEvent) =
        journal.add("block.break", mapOf("player" to e.player.name, "material" to e.block.type.name, "cancelled" to e.isCancelled))
    @EventHandler(priority = EventPriority.MONITOR) fun place(e: BlockPlaceEvent) =
        journal.add("block.place", mapOf("player" to e.player.name, "material" to e.blockPlaced.type.name, "cancelled" to e.isCancelled))
}
