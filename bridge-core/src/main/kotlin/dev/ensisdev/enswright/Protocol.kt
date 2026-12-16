package dev.ensisdev.enswright

import com.google.gson.Gson
import com.google.gson.JsonObject
import java.util.concurrent.atomic.AtomicLong

val gson = Gson()
class Unsupported(message: String) : RuntimeException(message)

fun JsonObject.text(key: String): String = get(key)?.asString ?: throw IllegalArgumentException("Missing $key")
fun JsonObject.number(key: String, default: Int = 0): Int = get(key)?.asInt ?: default

class Journal(private val capacity: Int = 10000) {
    private val entries = ArrayDeque<Map<String, Any?>>()
    private val sequence = AtomicLong()
    @Volatile var scenario = "interactive"
    @Synchronized fun add(type: String, data: Any?, source: String = "server") {
        if (entries.size == capacity) entries.removeFirst()
        entries.addLast(mapOf("seq" to sequence.incrementAndGet(), "timeNs" to System.nanoTime(),
            "scenario" to scenario, "source" to source, "type" to type, "data" to data))
    }
    @Synchronized fun read(after: Long = 0): Map<String, Any> = mapOf(
        "events" to entries.filter { (it["seq"] as Long) > after }, "latest" to sequence.get(),
        "oldest" to (entries.firstOrNull()?.get("seq") ?: 0),
        "truncated" to (entries.isNotEmpty() && after < (entries.first()["seq"] as Long) - 1))
}

fun response(request: JsonObject, action: (String, JsonObject) -> Any?): String {
    val id = request.get("id")
    return try {
        gson.toJson(mapOf("id" to id, "ok" to true,
            "result" to action(request.text("method"), request.getAsJsonObject("params") ?: JsonObject())))
    } catch (t: Throwable) {
        val cause = if (t is java.util.concurrent.ExecutionException) t.cause ?: t else t
        gson.toJson(mapOf("id" to id, "ok" to false, "error" to mapOf(
            "code" to when(cause) {
                is Unsupported, is UnsupportedOperationException -> "UNSUPPORTED"
                is IllegalArgumentException -> "INVALID_ARGUMENT"
                else -> "EXECUTION_ERROR"
            }, "message" to (cause.message ?: cause.javaClass.name), "details" to cause.javaClass.name)))
    }
}
