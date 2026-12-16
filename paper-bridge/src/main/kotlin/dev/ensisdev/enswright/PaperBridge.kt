package dev.ensisdev.enswright

import org.bukkit.plugin.java.JavaPlugin
import java.nio.file.Files
import java.util.concurrent.CompletableFuture
import java.util.function.Consumer

class PaperBridge : JavaPlugin() {
    private var rpc: RpcHttp? = null
    private lateinit var engine: Engine
    private val isFolia: Boolean by lazy {
        try {
            Class.forName("io.papermc.paper.threadedregions.RegionizedServer")
            true
        } catch (_: ClassNotFoundException) {
            false
        }
    }

    private fun runGlobal(task: () -> Unit) {
        if (!isFolia) {
            server.scheduler.runTask(this, Runnable(task))
            return
        }
        val scheduler = server.javaClass.getMethod("getGlobalRegionScheduler").invoke(server)
        val runMethod = scheduler.javaClass.methods.first {
            it.name == "run" && it.parameterCount == 2
        }
        runMethod.invoke(scheduler, this, Consumer<Any> { task() })
    }

    private fun scheduleHeartbeat() {
        if (!isFolia) {
            server.scheduler.runTaskTimer(this, Runnable { engine.observeTick() }, 1L, 1L)
            return
        }
        val scheduler = server.javaClass.getMethod("getGlobalRegionScheduler").invoke(server)
        val runAtFixedRate = scheduler.javaClass.methods.first {
            it.name == "runAtFixedRate" && it.parameterCount == 4
        }
        runAtFixedRate.invoke(scheduler, this, Consumer<Any> { engine.observeTick() }, 1L, 1L)
    }

    override fun onEnable() {
        val token = System.getenv("ENSWRIGHT_TOKEN") ?: error("ENSWRIGHT_TOKEN is required")
        val port = System.getenv("ENSWRIGHT_PORT")?.toInt() ?: error("ENSWRIGHT_PORT is required")
        val journal = Journal()
        engine = Engine(object : Backend { override val name = if (isFolia) "folia" else "paper" }, journal, this)
        server.pluginManager.registerEvents(Observer(journal), this)
        scheduleHeartbeat()
        rpc = RpcHttp(port, token) { request ->
            val result = CompletableFuture<String>()
            runGlobal {
                if (!result.isDone) result.complete(response(request, engine::handle))
            }
            result
        }
        logger.info("EnsWright bridge (${if (isFolia) "folia" else "bukkit/paper"}) ready on loopback port $port")
    }

    override fun onDisable() {
        rpc?.close()
        if (::engine.isInitialized) {
            dataFolder.mkdirs()
            Files.writeString(
                dataFolder.toPath().resolve("shutdown-report.json"),
                gson.toJson(engine.handle("report", com.google.gson.JsonObject()))
            )
            engine.close()
        }
    }
}
