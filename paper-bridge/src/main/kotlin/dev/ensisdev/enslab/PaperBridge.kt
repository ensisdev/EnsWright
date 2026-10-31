package dev.ensisdev.enslab

import org.bukkit.plugin.java.JavaPlugin
import java.nio.file.Files
import java.util.concurrent.CompletableFuture

class PaperBridge : JavaPlugin() {
    private var rpc: RpcHttp? = null
    private lateinit var engine: Engine
    override fun onEnable() {
        val token = System.getenv("ENSLAB_TOKEN") ?: error("ENSLAB_TOKEN is required")
        val port = System.getenv("ENSLAB_PORT")?.toInt() ?: error("ENSLAB_PORT is required")
        val journal = Journal()
        engine = Engine(object : Backend { override val name = "paper" }, journal, this)
        server.pluginManager.registerEvents(Observer(journal), this)
        server.scheduler.runTaskTimer(this, Runnable { engine.observeTick() }, 1L, 1L)
        rpc = RpcHttp(port, token) { request ->
            val result = CompletableFuture<String>()
            server.scheduler.runTask(this, Runnable {
                if (!result.isDone) result.complete(response(request, engine::handle))
            })
            result
        }
        logger.info("EnsLab bridge ready on loopback port $port")
    }
    override fun onDisable() {
        rpc?.close()
        if (::engine.isInitialized) {
            dataFolder.mkdirs()
            Files.writeString(dataFolder.toPath().resolve("shutdown-report.json"), gson.toJson(engine.handle("report", com.google.gson.JsonObject())))
            engine.close()
        }
    }
}
