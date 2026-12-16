package dev.ensisdev.enswright

import com.google.gson.JsonParser
import org.junit.jupiter.api.Test
import java.net.ServerSocket
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.util.concurrent.CompletableFuture
import java.util.concurrent.Executors
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class RpcHttpTest {
    @Test fun `unauthorized calls never dispatch and authorized calls preserve ids`() {
        val port = ServerSocket(0).use { it.localPort }
        val token = "local-test-token-01234567890123456789"
        val thread = Executors.newSingleThreadExecutor { r -> Thread(r, "test-main-thread") }
        var dispatched = 0
        RpcHttp(port, token) { request ->
            CompletableFuture.supplyAsync({
                dispatched++
                response(request) { _, _ -> mapOf("thread" to Thread.currentThread().name) }
            }, thread)
        }.use {
            val client = HttpClient.newHttpClient()
            fun send(auth: String) = client.send(HttpRequest.newBuilder(URI("http://127.0.0.1:$port/rpc"))
                .header("Authorization", auth).POST(HttpRequest.BodyPublishers.ofString("""{"id":7,"method":"test","params":{}}""")).build(), HttpResponse.BodyHandlers.ofString())
            assertEquals(401, send("Bearer wrong").statusCode())
            assertEquals(0, dispatched)
            val response = send("Bearer $token")
            assertEquals(200, response.statusCode())
            val parsed = JsonParser.parseString(response.body()).asJsonObject
            assertEquals(7, parsed.get("id").asInt)
            assertTrue(parsed.get("ok").asBoolean)
            assertEquals("test-main-thread", parsed.getAsJsonObject("result").get("thread").asString)
        }
        thread.shutdownNow()
    }
}
