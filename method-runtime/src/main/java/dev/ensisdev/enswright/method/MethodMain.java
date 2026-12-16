package dev.ensisdev.enswright.method;

import com.google.gson.*;
import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.lang.reflect.*;
import java.lang.management.ManagementFactory;
import java.util.*;

/** Run public static methods in a child JVM, without Bukkit or a Minecraft server. */
public final class MethodMain {
    private static final Gson GSON = new Gson();
    private static URLClassLoader loader;
    public static void main(String[] args) throws Exception {
        PrintStream protocol = System.out;
        System.setOut(System.err);
        try (BufferedReader input = new BufferedReader(new InputStreamReader(System.in))) {
            String line;
            while ((line = input.readLine()) != null) {
                JsonElement id = JsonNull.INSTANCE;
                Map<String,Object> output = new HashMap<>();
                try {
                    JsonObject request = JsonParser.parseString(line).getAsJsonObject();
                    id = request.get("id");
                    JsonObject p = request.has("params") ? request.getAsJsonObject("params") : new JsonObject();
                    Object result = handle(request.get("method").getAsString(), p);
                    output.put("ok", true); output.put("result", result);
                } catch (Throwable error) {
                    Throwable cause = error instanceof InvocationTargetException ? error.getCause() : error;
                    output.put("ok", false); output.put("error", Map.of("code", cause instanceof UnsupportedOperationException ? "UNSUPPORTED" : "METHOD_ERROR", "message", cause.toString()));
                }
                output.put("id", id);
                protocol.println("@enswright " + GSON.toJson(output)); protocol.flush();
            }
        } finally { if (loader != null) loader.close(); }
    }

    private static Class<?> type(String name) throws ClassNotFoundException {
        return switch (name) {
            case "int" -> int.class; case "long" -> long.class; case "double" -> double.class;
            case "float" -> float.class; case "boolean" -> boolean.class;
            case "short" -> short.class; case "byte" -> byte.class; case "char" -> char.class;
            default -> Class.forName(name, false, loader);
        };
    }
    private static Object handle(String operation, JsonObject p) throws Exception {
        switch (operation) {
            case "capabilities": return Map.of("backend", "method", "operations", List.of("capabilities", "jar.load", "method.list", "method.invoke", "report"),
                "limits", List.of("public static methods only", "JSON-convertible arguments and return values", "No Paper API provided", "Timing is diagnostic; use JMH for benchmark claims"));
            case "jar.load": {
                if (loader != null) throw new IllegalStateException("Use a new session to load another classpath");
                var paths = new ArrayList<URL>();
                paths.add(Path.of(p.get("path").getAsString()).toUri().toURL());
                if (p.has("dependencies")) for (var dep : p.getAsJsonArray("dependencies")) paths.add(Path.of(dep.getAsString()).toUri().toURL());
                loader = new URLClassLoader(paths.toArray(URL[]::new), MethodMain.class.getClassLoader());
                return Map.of("loaded", true);
            }
            case "method.list": {
                if (loader == null) throw new IllegalStateException("Load a JAR first");
                Class<?> target = Class.forName(p.get("class").getAsString(), false, loader);
                return Arrays.stream(target.getDeclaredMethods()).map(method -> Map.of("name", method.getName(),
                    "parameters", Arrays.stream(method.getParameterTypes()).map(Class::getName).toList(),
                    "returnType", method.getReturnType().getName(), "public", Modifier.isPublic(method.getModifiers()),
                    "static", Modifier.isStatic(method.getModifiers()))).toList();
            }
            case "method.invoke": {
                if (loader == null) throw new IllegalStateException("Load a JAR first");
                var types = p.getAsJsonArray("parameterTypes");
                var values = p.getAsJsonArray("arguments");
                if (types.size() != values.size()) throw new IllegalArgumentException("Argument count mismatch");
                Class<?>[] signature = new Class<?>[types.size()]; Object[] arguments = new Object[types.size()];
                for (int i = 0; i < types.size(); i++) { signature[i] = type(types.get(i).getAsString()); arguments[i] = GSON.fromJson(values.get(i), signature[i]); }
                Class<?> target = Class.forName(p.get("class").getAsString(), true, loader);
                Method method = target.getMethod(p.get("method").getAsString(), signature);
                if (!Modifier.isStatic(method.getModifiers())) throw new UnsupportedOperationException("Instance method requires an explicit fixture adapter");
                var bean = ManagementFactory.getThreadMXBean();
                long thread = Thread.currentThread().threadId();
                var allocation = bean instanceof com.sun.management.ThreadMXBean b && b.isThreadAllocatedMemorySupported() ? b : null;
                if (allocation != null && !allocation.isThreadAllocatedMemoryEnabled()) allocation.setThreadAllocatedMemoryEnabled(true);
                long before = allocation == null ? -1 : allocation.getThreadAllocatedBytes(thread);
                long start = System.nanoTime();
                Object value = method.invoke(null, arguments);
                long elapsed = System.nanoTime() - start;
                long allocated = allocation == null ? -1 : allocation.getThreadAllocatedBytes(thread) - before;
                var result = new HashMap<String,Object>();
                result.put("value", value); result.put("elapsedNs", elapsed); result.put("threadAllocatedBytes", allocated);
                result.put("measurement", "single invocation including reflection; class initialization and argument conversion excluded; not a benchmark");
                return result;
            }
            case "report": return Map.of("backend", "method", "loaded", loader != null);
            default: throw new UnsupportedOperationException(operation);
        }
    }
}
