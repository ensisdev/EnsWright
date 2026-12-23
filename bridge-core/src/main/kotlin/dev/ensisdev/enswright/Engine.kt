package dev.ensisdev.enswright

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
    fun act(player: Player, params: JsonObject): Any = throw Unsupported("Player actions on a real server come from protocol bots")
    fun tick(): Int = Bukkit.getCurrentTick()
    /** Average cost of the last `count` ticks, without the pause between ticks. */
    fun tickMs(tick: Int, count: Int): Double? = try {
        val times = Bukkit.getServer().tickTimes
        (1..count.coerceAtMost(times.size)).map { times[Math.floorMod(tick - it, times.size)] }.average() / 1e6
    } catch (_: Throwable) { null }
}

class Engine(val backend: Backend, val journal: Journal, val owner: Plugin? = null) {
    private val objects = Objects()
    private val explore = Explore(this, backend)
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

    fun capabilities(): Any = mapOf("schema" to "enswright.rpc/v1", "backend" to backend.name,
        "serverVersion" to Bukkit.getVersion(), "operations" to listOf(
            "capabilities", "discover", "scenario.begin", "player.list", "player.state", "player.command",
            "player.permission", "player.op", "player.teleport", "player.give", "inventory.snapshot", "inventory.close",
            "console.command", "world.block.get", "world.block.set", "world.entities", "world.entity.spawn",
            "world.displays", "world.region.blocks",
            "events", "metrics", "report", "debug.threads", "profiler.jfr.start", "profiler.jfr.stop", "object.get", "object.methods", "object.invoke", "object.construct", "object.static", "object.elements", "object.release",
            "explore.observe", "explore.suggest", "explore.prepare") + if (backend.name == "mock") listOf(
            "player.create", "plugin.load", "time.advance", "player.messages", "inventory.click", "explore.act") else emptyList(),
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
                "discover" -> {
                    // A backend may lack one of these lists; the others are still useful, and the gap is named.
                    val missing = mutableListOf<String>()
                    fun part(name: String, read: () -> Any?): Any? = try { read() } catch (e: RuntimeException) {
                        missing.add("$name: ${e.javaClass.simpleName}"); emptyList<Any>()
                    }
                    mapOf(
                        "plugins" to part("plugins") { Bukkit.getPluginManager().plugins.map { mapOf("name" to it.name,
                            "version" to it.description.version, "enabled" to it.isEnabled,
                            "commands" to it.description.commands, "permissions" to it.description.permissions.map { p -> p.name }) } },
                        "commands" to part("commands") { Bukkit.getServer().commandMap.knownCommands.entries.take(5000).map { (name, cmd) ->
                            mapOf("name" to name, "class" to cmd.javaClass.name, "description" to cmd.description,
                                "permission" to cmd.permission, "aliases" to cmd.aliases) } },
                        "listeners" to part("listeners") { org.bukkit.event.HandlerList.getHandlerLists().flatMap { it.registeredListeners.toList() }
                            .map { mapOf("plugin" to it.plugin.name, "listener" to it.listener.javaClass.name, "priority" to it.priority.name) }.distinct() },
                        "tasks" to part("tasks") { Bukkit.getScheduler().pendingTasks.map { mapOf("id" to it.taskId, "plugin" to it.owner.name, "sync" to it.isSync) } },
                        "unavailable" to missing)
                }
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
                "world.displays" -> collectDisplays(params)
                "world.region.blocks" -> collectRegionBlocks(params)
                "events" -> journal.read(params.get("after")?.asLong ?: 0)
                "metrics" -> metrics()
                "profiler.jfr.start" -> {
                    require(recording == null) { "A recording is already active; stop it first" }
                    val seconds = params.number("duration_seconds", 30).also { require(it in 1..3600) }
                    val file = java.nio.file.Path.of("enswright-recording-${++recordingSequence}.jfr").toAbsolutePath()
                    val current = jdk.jfr.Recording(jdk.jfr.Configuration.getConfiguration("profile"))
                    current.name = "EnsWright"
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
                else -> if (method.startsWith("explore.")) explore.handle(method, params) else if (method.startsWith("object.")) objects.handle(method, params) else throw Unsupported("Unknown operation: $method")
            }
            if (method !in setOf("events", "metrics", "report", "capabilities", "explore.observe", "explore.suggest")) journal.add("operation", mapOf(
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

    private fun collectDisplays(params: JsonObject): List<Map<String, Any?>> {
        val worldName = params.get("world")?.asString ?: "world"
        val world = Bukkit.getWorld(worldName) ?: throw IllegalArgumentException("Unknown world: $worldName")
        val hasCenter = params.has("x") && params.has("y") && params.has("z")
        val cx = if (hasCenter) params.get("x").asDouble else 0.0
        val cy = if (hasCenter) params.get("y").asDouble else 0.0
        val cz = if (hasCenter) params.get("z").asDouble else 0.0
        val radius = params.get("radius")?.asDouble ?: 64.0
        val radiusSq = radius * radius
        val out = mutableListOf<Map<String, Any?>>()
        for (entity in world.entities) {
            if (out.size >= 1000) break
            val loc = entity.location
            if (hasCenter) {
                val dx = loc.x - cx; val dy = loc.y - cy; val dz = loc.z - cz
                if (dx * dx + dy * dy + dz * dz > radiusSq) continue
            }
            val displayClass = try { Class.forName("org.bukkit.entity.Display") } catch (_: Throwable) { null }
            if (displayClass == null || !displayClass.isInstance(entity)) continue
            val entry = linkedMapOf<String, Any?>(
                "uuid" to entity.uniqueId.toString(),
                "type" to entity.type.name,
                "x" to loc.x, "y" to loc.y, "z" to loc.z,
                "yaw" to loc.yaw.toDouble(), "pitch" to loc.pitch.toDouble()
            )
            try {
                val tr = entity.javaClass.getMethod("getTransformation").invoke(entity)
                val t = tr.javaClass.getMethod("getTranslation").invoke(tr)
                val s = tr.javaClass.getMethod("getScale").invoke(tr)
                val lr = tr.javaClass.getMethod("getLeftRotation").invoke(tr)
                val rr = tr.javaClass.getMethod("getRightRotation").invoke(tr)
                fun vec3(v: Any): List<Double> {
                    val c = v.javaClass
                    return listOf(
                        (c.getField("x").get(v) as Number).toDouble(),
                        (c.getField("y").get(v) as Number).toDouble(),
                        (c.getField("z").get(v) as Number).toDouble()
                    )
                }
                fun quat4(q: Any): List<Double> {
                    val c = q.javaClass
                    return listOf(
                        (c.getField("x").get(q) as Number).toDouble(),
                        (c.getField("y").get(q) as Number).toDouble(),
                        (c.getField("z").get(q) as Number).toDouble(),
                        (c.getField("w").get(q) as Number).toDouble()
                    )
                }
                entry["transformation"] = mapOf(
                    "translation" to vec3(t),
                    "scale" to vec3(s),
                    "left_rotation" to quat4(lr),
                    "right_rotation" to quat4(rr)
                )
            } catch (_: Throwable) {}
            try { entry["billboard"] = entity.javaClass.getMethod("getBillboard").invoke(entity)?.toString() } catch (_: Throwable) {}
            try { entry["viewRange"] = entity.javaClass.getMethod("getViewRange").invoke(entity) } catch (_: Throwable) {}
            try {
                val bd = entity.javaClass.getMethod("getBlock").invoke(entity) as? org.bukkit.block.data.BlockData
                if (bd != null) entry["block_state"] = mapOf("material" to bd.material.name, "data" to bd.asString)
            } catch (_: Throwable) {}
            try {
                val stack = entity.javaClass.getMethod("getItemStack").invoke(entity) as? ItemStack
                if (stack != null) entry["item"] = item(stack, -1)
            } catch (_: Throwable) {}
            try {
                val text = entity.javaClass.getMethod("getText").invoke(entity) as? String
                if (text != null) entry["text"] = text
            } catch (_: Throwable) {}
            out.add(entry)
        }
        return out
    }

    private fun collectRegionBlocks(params: JsonObject): Map<String, Any?> {
        val worldName = params.get("world")?.asString ?: "world"
        val world = Bukkit.getWorld(worldName) ?: throw IllegalArgumentException("Unknown world: $worldName")
        val minX = params.number("minX"); val minY = params.number("minY"); val minZ = params.number("minZ")
        val maxX = params.number("maxX"); val maxY = params.number("maxY"); val maxZ = params.number("maxZ")
        require(maxX >= minX && maxY >= minY && maxZ >= minZ) { "Invalid region bounds" }
        require((maxX - minX + 1) <= 32 && (maxY - minY + 1) <= 32 && (maxZ - minZ + 1) <= 32) {
            "Region size must be at most 32x32x32"
        }
        val blocks = mutableListOf<Map<String, Any?>>()
        for (x in minX..maxX) for (y in minY..maxY) for (z in minZ..maxZ) {
            val b = world.getBlockAt(x, y, z)
            if (!b.type.isAir) {
                blocks.add(mapOf("x" to x, "y" to y, "z" to z, "material" to b.type.name, "data" to b.blockData.asString))
            }
        }
        return mapOf("world" to world.name, "blocks" to blocks)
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
