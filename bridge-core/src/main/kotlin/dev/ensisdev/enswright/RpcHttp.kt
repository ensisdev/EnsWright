package dev.ensisdev.enswright

import com.google.gson.JsonParser
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.concurrent.CompletableFuture
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class RpcHttp(port: Int, private val token: String,
              dispatch: (com.google.gson.JsonObject) -> CompletableFuture<String>) : AutoCloseable {
    private val executor = Executors.newFixedThreadPool(2)
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", port), 16)
    init {
        require(token.length >= 24) { "ENSWRIGHT_TOKEN must contain at least 24 characters" }
        server.executor = executor
        server.createContext("/rpc") { exchange ->
            try {
                val auth = exchange.requestHeaders.getFirst("Authorization") ?: ""
                if (!MessageDigest.isEqual(auth.toByteArray(), "Bearer $token".toByteArray())) {
                    exchange.sendResponseHeaders(401, -1)
                } else if (exchange.requestMethod != "POST" || exchange.requestURI.path != "/rpc") {
                    exchange.sendResponseHeaders(405, -1)
                } else {
                    val bytes = exchange.requestBody.readNBytes(1_048_577)
                    if (bytes.size > 1_048_576) {
                        exchange.sendResponseHeaders(413, -1)
                    } else {
                        val request = JsonParser.parseString(String(bytes, StandardCharsets.UTF_8)).asJsonObject
                        val future = dispatch(request)
                        val result = try { future.get(15, TimeUnit.SECONDS) } catch (t: java.util.concurrent.TimeoutException) {
                            future.cancel(false)
                            gson.toJson(mapOf("id" to request.get("id"), "ok" to false,
                                "error" to mapOf("code" to "MAIN_THREAD_TIMEOUT", "message" to "No main-thread response; in-flight actions may have completed")))
                        }
                        val output = result.toByteArray(StandardCharsets.UTF_8)
                        exchange.responseHeaders.set("Content-Type", "application/json; charset=utf-8")
                        exchange.sendResponseHeaders(200, output.size.toLong())
                        exchange.responseBody.write(output)
                    }
                }
            } catch (_: Throwable) {
                try { exchange.sendResponseHeaders(400, -1) } catch (_: Throwable) { }
            } finally { exchange.close() }
        }
        server.start()
    }
    override fun close() { server.stop(0); executor.shutdownNow() }
}
