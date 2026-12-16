package dev.ensisdev.enswright

import com.google.gson.JsonElement
import com.google.gson.JsonObject
import org.bukkit.Bukkit
import java.lang.reflect.Modifier
import java.util.IdentityHashMap

/** Live object handles are session-local and accessed only on the server thread. */
class Objects {
    private val values = linkedMapOf<String, Any>()
    private val reverse = IdentityHashMap<Any, String>()
    private var sequence = 0L

    private fun type(name: String, loader: ClassLoader = Bukkit.getServer().javaClass.classLoader): Class<*> = when (name) {
        "int" -> Int::class.javaPrimitiveType!!; "long" -> Long::class.javaPrimitiveType!!
        "double" -> Double::class.javaPrimitiveType!!; "float" -> Float::class.javaPrimitiveType!!
        "boolean" -> Boolean::class.javaPrimitiveType!!; "byte" -> Byte::class.javaPrimitiveType!!
        "short" -> Short::class.javaPrimitiveType!!; "char" -> Char::class.javaPrimitiveType!!
        else -> try { Class.forName(name, false, loader) } catch (missing: ClassNotFoundException) {
            Bukkit.getPluginManager().plugins.asSequence().mapNotNull { plugin ->
                try { Class.forName(name, false, plugin.javaClass.classLoader) } catch (_: ClassNotFoundException) { null }
            }.firstOrNull() ?: throw missing
        }
    }

    private fun lookup(handle: String): Any = values[handle] ?: throw IllegalArgumentException("Unknown or released handle: $handle")
    private fun encode(value: Any?): Any? = when (value) {
        null, is String, is Number, is Boolean -> value
        is Char -> value.toString()
        is Enum<*> -> mapOf("enum" to value.javaClass.name, "name" to value.name)
        else -> {
            val handle = reverse[value] ?: run {
                require(values.size < 10000) { "Handle limit reached; release unused handles" }
                val id = "object-${++sequence}"
                values[id] = value; reverse[value] = id; id
            }
            mapOf("handle" to handle, "class" to value.javaClass.name)
        }
    }
    private fun decode(value: JsonElement, target: Class<*>): Any? {
        if (value.isJsonNull) { require(!target.isPrimitive); return null }
        if (value.isJsonObject && value.asJsonObject.has("handle")) {
            val obj = lookup(value.asJsonObject.text("handle"))
            require(target.isInstance(obj)) { "Handle is not a ${target.name}" }
            return obj
        }
        if (target.isEnum) {
            val name = if (value.isJsonObject) value.asJsonObject.text("name") else value.asString
            return target.enumConstants.firstOrNull { (it as Enum<*>).name == name }
                ?: throw IllegalArgumentException("Unknown ${target.name} enum value: $name")
        }
        return gson.fromJson(value, target)
    }
    fun handle(method: String, p: JsonObject): Any? = when (method) {
        "object.get" -> encode(when (p.text("root")) {
            "server" -> Bukkit.getServer()
            "player" -> Bukkit.getPlayerExact(p.text("name")) ?: throw IllegalArgumentException("Unknown player")
            "world" -> Bukkit.getWorld(p.text("name")) ?: throw IllegalArgumentException("Unknown world")
            "plugin" -> Bukkit.getPluginManager().getPlugin(p.text("name")) ?: throw IllegalArgumentException("Unknown plugin")
            else -> throw IllegalArgumentException("root must be server/player/world/plugin")
        })
        "object.methods" -> lookup(p.text("handle")).javaClass.methods.map { m ->
            mapOf("name" to m.name, "declaringClass" to m.declaringClass.name,
                "parameters" to m.parameterTypes.map { it.name }, "returns" to m.returnType.name,
                "static" to Modifier.isStatic(m.modifiers))
        }.distinct()
        "object.invoke" -> {
            val instance = lookup(p.text("handle"))
            val types = p.getAsJsonArray("parameterTypes").map { type(it.asString, instance.javaClass.classLoader) }.toTypedArray()
            val arguments = p.getAsJsonArray("arguments")
            require(arguments.size() == types.size) { "Argument count mismatch" }
            val m = instance.javaClass.getMethod(p.text("method"), *types)
            m.trySetAccessible()
            encode(m.invoke(instance, *types.mapIndexed { index, cls -> decode(arguments[index], cls) }.toTypedArray()))
        }
        "object.construct" -> {
            val cls = type(p.text("class"))
            val types = p.getAsJsonArray("parameterTypes").map { type(it.asString) }.toTypedArray()
            val arguments = p.getAsJsonArray("arguments")
            require(arguments.size() == types.size)
            encode(cls.getConstructor(*types).newInstance(*types.mapIndexed { index, t -> decode(arguments[index], t) }.toTypedArray()))
        }
        "object.static" -> {
            val cls = type(p.text("class"))
            val types = p.getAsJsonArray("parameterTypes").map { type(it.asString, cls.classLoader ?: Bukkit.getServer().javaClass.classLoader) }.toTypedArray()
            val arguments = p.getAsJsonArray("arguments")
            require(arguments.size() == types.size)
            val method = cls.getMethod(p.text("method"), *types)
            require(Modifier.isStatic(method.modifiers)) { "Method must be static" }
            encode(method.invoke(null, *types.mapIndexed { index, t -> decode(arguments[index], t) }.toTypedArray()))
        }
        "object.elements" -> {
            val value = lookup(p.text("handle"))
            val offset = p.number("offset").also { require(it >= 0) }
            val limit = p.number("limit", 100).also { require(it in 1..1000) }
            when {
                value is Iterable<*> -> value.drop(offset).take(limit).map(::encode)
                value is Map<*, *> -> value.entries.drop(offset).take(limit).map { mapOf("key" to encode(it.key), "value" to encode(it.value)) }
                value.javaClass.isArray -> (offset until minOf(java.lang.reflect.Array.getLength(value), offset + limit))
                    .map { encode(java.lang.reflect.Array.get(value, it)) }
                else -> throw IllegalArgumentException("Handle is not a collection, map or array")
            }
        }
        "object.release" -> {
            val value = values.remove(p.text("handle")); if (value != null) reverse.remove(value)
            mapOf("released" to (value != null), "remaining" to values.size)
        }
        else -> throw Unsupported(method)
    }
}
