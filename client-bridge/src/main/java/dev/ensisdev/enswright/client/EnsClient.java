package dev.ensisdev.enswright.client;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.message.v1.ClientReceiveMessageEvents;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientLifecycleEvents;
import net.fabricmc.fabric.api.client.rendering.v1.HudRenderCallback;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.TitleScreen;
import net.minecraft.client.gui.widget.ClickableWidget;
import net.minecraft.client.gui.screen.multiplayer.ConnectScreen;
import net.minecraft.client.network.ServerAddress;
import net.minecraft.client.network.ServerInfo;
import net.minecraft.client.util.ScreenshotRecorder;
import net.minecraft.registry.Registries;
import net.minecraft.screen.slot.SlotActionType;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;

/**
 * Compat notes (documentation only, no behaviour change): the
 * version-specific Fabric/Minecraft APIs used by this bridge are
 * the parts that must be isolated behind a small per-version Compat
 * shim before other Minecraft versions (see
 * python/enswright/client_versions.py) can be built:
 * <ul>
 *   <li>{@code HudRenderCallback.EVENT} (onInitializeClient): the
 *       second lambda parameter is a {@code float} tickDelta in
 *       &le;1.21.1 but a {@code RenderTickCounter} in &ge;1.21.2;
 *       this bridge ignores it, so only the lambda type differs.</li>
 *   <li>{@code ClientReceiveMessageEvents.GAME/CHAT} (onInitializeClient):
 *       GAME is {@code (Text, boolean overlay)}; CHAT is
 *       {@code (Text, SignedMessage, GameProfile, MessageIndicator, long)};
 *       verify the functional-interface arities per Fabric API release.</li>
 *   <li>{@code ConnectScreen.connect(...)} (client.connect): in 1.21.4 it
 *       takes (parent, client, ServerAddress, ServerInfo, boolean
 *       quickPlay, TransferOrigin); arg count and the
 *       {@code ServerInfo.ServerType}/{@code TransferOrigin} types
 *       differ across versions and must be checked per version.</li>
 *   <li>{@code ScreenshotRecorder.takeScreenshot(framebuffer)}
 *       (client.screenshot): returns a {@code NativeImage} consumed
 *       with try-with-resources here; verify the return type per version.</li>
 *   <li>{@code capabilities} reports a hard-coded {@code "1.21.4"};
 *       a Compat shim should supply the built Minecraft version.</li>
 * </ul>
 */
public final class EnsClient implements ClientModInitializer {
    public static volatile EnsClient INSTANCE;
    private final Gson gson = new Gson();
    private final ArrayDeque<Map<String,Object>> events = new ArrayDeque<>();
    private final ArrayDeque<String> messages = new ArrayDeque<>();
    private HttpServer server;
    private ExecutorService executor;
    private long sequence = 0;
    private String scenario = "interactive";
    private int releaseAt = -1;
    private int ticks = 0;
    private long renderedFrames = 0;

    @Override public void onInitializeClient() {
        INSTANCE = this;
        HudRenderCallback.EVENT.register((context, tickCounter) -> renderedFrames++);
        String token = System.getenv("ENSWRIGHT_TOKEN");
        String port = System.getenv("ENSWRIGHT_CLIENT_PORT");
        if (port == null || token == null || token.length() < 24) {
            System.err.println("EnsWright client bridge disabled: missing port/token");
            return;
        }
        ClientReceiveMessageEvents.GAME.register((text, overlay) -> recordMessage(text.getString(), overlay ? "actionbar" : "game"));
        ClientReceiveMessageEvents.CHAT.register((text, signedMessage, sender, params, receptionTimestamp) -> recordMessage(text.getString(), "chat"));
        ClientTickEvents.END_CLIENT_TICK.register(client -> {
            ticks++;
            if (releaseAt >= 0 && ticks >= releaseAt) { releaseKeys(client); releaseAt = -1; }
        });
        try {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", Integer.parseInt(port)), 16);
            executor = Executors.newFixedThreadPool(2);
            server.setExecutor(executor);
            server.createContext("/rpc", exchange -> {
                try {
                    String auth = exchange.getRequestHeaders().getFirst("Authorization");
                    if (auth == null || !MessageDigest.isEqual(auth.getBytes(StandardCharsets.UTF_8), ("Bearer " + token).getBytes(StandardCharsets.UTF_8))) {
                        exchange.sendResponseHeaders(401, -1); return;
                    }
                    if (!exchange.getRequestMethod().equals("POST") || !exchange.getRequestURI().getPath().equals("/rpc")) {
                        exchange.sendResponseHeaders(405, -1); return;
                    }
                    byte[] bytes = exchange.getRequestBody().readNBytes(1048577);
                    if (bytes.length > 1048576) { exchange.sendResponseHeaders(413, -1); return; }
                    JsonObject request = JsonParser.parseString(new String(bytes, StandardCharsets.UTF_8)).getAsJsonObject();
                    CompletableFuture<String> future = new CompletableFuture<>();
                    MinecraftClient.getInstance().execute(() -> {
                        if (future.isDone()) return;
                        Map<String,Object> response = new HashMap<>();
                        response.put("id", request.get("id"));
                        try {
                            Object result = handle(request.get("method").getAsString(), request.has("params") ? request.getAsJsonObject("params") : new JsonObject());
                            response.put("ok", true); response.put("result", result);
                        } catch (Throwable error) {
                            response.put("ok", false); response.put("error", Map.of("code", error instanceof UnsupportedOperationException ? "UNSUPPORTED" : "CLIENT_ERROR", "message", error.toString()));
                        }
                        future.complete(gson.toJson(response));
                    });
                    String result;
                    try { result = future.get(15, TimeUnit.SECONDS); }
                    catch (TimeoutException error) {
                        future.cancel(false);
                        result = gson.toJson(Map.of("id", request.get("id"), "ok", false,
                            "error", Map.of("code", "CLIENT_TIMEOUT", "message", "Client main thread did not respond; in-flight action may have completed")));
                    }
                    byte[] body = result.getBytes(StandardCharsets.UTF_8);
                    exchange.getResponseHeaders().set("Content-Type", "application/json");
                    exchange.sendResponseHeaders(200, body.length);
                    exchange.getResponseBody().write(body);
                } catch (Throwable ignored) {
                    try { exchange.sendResponseHeaders(400, -1); } catch (Exception ignoredAgain) { }
                } finally { exchange.close(); }
            });
            server.start();
            ClientLifecycleEvents.CLIENT_STOPPING.register(client -> { server.stop(0); executor.shutdownNow(); });
        } catch (Exception error) { throw new RuntimeException("Cannot start EnsWright client bridge", error); }
    }

    private void recordMessage(String message, String kind) {
        if (messages.size() == 1000) messages.removeFirst();
        messages.addLast(message);
        record("message." + kind, Map.of("text", message));
    }
    private synchronized void record(String type, Object data) {
        if (events.size() == 10000) events.removeFirst();
        events.addLast(Map.of("seq", ++sequence, "type", type, "data", data, "scenario", scenario, "source", "client"));
    }
    public static void observe(String type, Object data) {
        EnsClient instance = INSTANCE;
        if (instance != null) instance.record(type, data);
    }
    private void releaseKeys(MinecraftClient mc) {
        mc.options.forwardKey.setPressed(false); mc.options.backKey.setPressed(false);
        mc.options.leftKey.setPressed(false); mc.options.rightKey.setPressed(false);
        mc.options.jumpKey.setPressed(false); mc.options.sneakKey.setPressed(false);
    }
    private void requirePlayer(MinecraftClient mc) {
        if (mc.player == null || mc.getNetworkHandler() == null) throw new IllegalStateException("Client has not joined a world");
    }
    private Object inventory(MinecraftClient mc) {
        requirePlayer(mc);
        var handler = mc.player.currentScreenHandler;
        var items = new ArrayList<Map<String,Object>>();
        handler.slots.forEach(slot -> {
            var stack = slot.getStack();
            if (!stack.isEmpty()) items.add(Map.of("slot", slot.id, "material", Registries.ITEM.getId(stack.getItem()).toString(),
                "amount", stack.getCount(), "name", stack.getName().getString()));
        });
        return Map.of("title", mc.currentScreen == null ? "" : mc.currentScreen.getTitle().getString(),
            "size", handler.slots.size(), "syncId", handler.syncId, "items", items, "source", "client",
            "slotScope", "full screen handler including player inventory");
    }
    private Object handle(String method, JsonObject p) throws Exception {
        MinecraftClient mc = MinecraftClient.getInstance();
        record("operation", Map.of("method", method, "params", p));
        switch (method) {
            case "capabilities": return Map.of("backend", "client", "minecraft", "1.21.4", "operations", List.of(
                "capabilities", "scenario.begin", "client.connect", "client.state", "player.command", "player.chat", "player.messages", "player.look",
                "player.move", "inventory.snapshot", "inventory.click", "inventory.close", "client.screenshot", "client.screen", "client.mouse", "client.key", "client.text", "events", "report"));
            case "scenario.begin": scenario = p.get("name").getAsString(); return Map.of("scenario", scenario);
            case "client.connect": {
                if (mc.getOverlay() != null) throw new IllegalStateException("Client resource loading is still active; wait until client.state.overlay is empty");
                String host = p.has("host") ? p.get("host").getAsString() : "127.0.0.1";
                if (!List.of("localhost", "127.0.0.1", "::1").contains(host)) throw new IllegalArgumentException("This build connects to local lab servers only");
                String address = host + ":" + p.get("port").getAsInt();
                ConnectScreen.connect(new TitleScreen(), mc, ServerAddress.parse(address),
                    new ServerInfo("EnsWright", address, ServerInfo.ServerType.OTHER), false, null);
                return Map.of("requested", true);
            }
            case "client.state": return Map.of("connected", mc.player != null, "renderedFrames", renderedFrames, "screen", mc.currentScreen == null ? "" : mc.currentScreen.getClass().getSimpleName(),
                "title", mc.currentScreen == null ? "" : mc.currentScreen.getTitle().getString(), "overlay", mc.getOverlay() == null ? "" : mc.getOverlay().getClass().getSimpleName());
            case "client.screen": {
                var widgets = new ArrayList<Map<String,Object>>();
                if (mc.currentScreen != null) for (var child : mc.currentScreen.children()) {
                    if (child instanceof ClickableWidget widget) widgets.add(Map.of("class", widget.getClass().getName(),
                        "text", widget.getMessage().getString(), "x", widget.getX(), "y", widget.getY(), "width", widget.getWidth(), "height", widget.getHeight(),
                        "active", widget.active, "visible", widget.visible));
                }
                return Map.of("title", mc.currentScreen == null ? "" : mc.currentScreen.getTitle().getString(), "widgets", widgets,
                    "width", mc.getWindow().getScaledWidth(), "height", mc.getWindow().getScaledHeight());
            }
            case "client.mouse": {
                if (mc.currentScreen == null) throw new IllegalStateException("No screen open; use player movement or inventory operations in world");
                double x = p.get("x").getAsDouble(), y = p.get("y").getAsDouble();
                int button = p.has("button") ? p.get("button").getAsInt() : 0;
                boolean handled = mc.currentScreen.mouseClicked(x, y, button);
                if (mc.currentScreen != null) mc.currentScreen.mouseReleased(x, y, button);
                return Map.of("handled", handled);
            }
            case "client.key": {
                if (mc.currentScreen == null) throw new IllegalStateException("No screen open");
                int key = p.get("key").getAsInt(), scan = p.has("scan") ? p.get("scan").getAsInt() : 0, mods = p.has("modifiers") ? p.get("modifiers").getAsInt() : 0;
                boolean handled = mc.currentScreen.keyPressed(key, scan, mods);
                if (mc.currentScreen != null) mc.currentScreen.keyReleased(key, scan, mods);
                return Map.of("handled", handled);
            }
            case "client.text": {
                if (mc.currentScreen == null) throw new IllegalStateException("No screen open");
                String value = p.get("text").getAsString();
                if (value.length() > 4096) throw new IllegalArgumentException("Text too long");
                int handled = 0;
                for (char letter : value.toCharArray()) if (mc.currentScreen.charTyped(letter, 0)) handled++;
                return Map.of("handledCharacters", handled);
            }
            case "player.command": requirePlayer(mc); mc.getNetworkHandler().sendChatCommand(p.get("command").getAsString().replaceFirst("^/", "")); return true;
            case "player.chat": {
                requirePlayer(mc);
                String value = p.has("text") ? p.get("text").getAsString() : p.has("message") ? p.get("message").getAsString() : "";
                if (value.isBlank() || value.length() > 256) throw new IllegalArgumentException("Chat text must be 1..256 characters");
                mc.getNetworkHandler().sendChatMessage(value);
                return true;
            }
            case "player.messages": { var copy = new ArrayList<>(messages); messages.clear(); return copy; }
            case "player.look": requirePlayer(mc); mc.player.setYaw(p.get("yaw").getAsFloat()); mc.player.setPitch(p.get("pitch").getAsFloat()); return true;
            case "player.move": {
                requirePlayer(mc);
                int duration = p.has("ticks") ? p.get("ticks").getAsInt() : 1;
                if (duration < 1 || duration > 1200) throw new IllegalArgumentException("ticks must be 1..1200");
                releaseKeys(mc);
                var key = switch (p.get("direction").getAsString()) {
                    case "forward" -> mc.options.forwardKey; case "back" -> mc.options.backKey;
                    case "left" -> mc.options.leftKey; case "right" -> mc.options.rightKey;
                    case "jump" -> mc.options.jumpKey; case "sneak" -> mc.options.sneakKey;
                    default -> throw new IllegalArgumentException("Unknown direction");
                };
                key.setPressed(true); releaseAt = ticks + duration;
                return Map.of("requestedTicks", duration);
            }
            case "inventory.snapshot": return inventory(mc);
            case "inventory.close": requirePlayer(mc); mc.player.closeHandledScreen(); return true;
            case "inventory.click": {
                requirePlayer(mc);
                int slot = p.get("slot").getAsInt(), button = p.has("button") ? p.get("button").getAsInt() : 0;
                if (slot < 0 || slot >= mc.player.currentScreenHandler.slots.size()) throw new IllegalArgumentException("Slot outside handler");
                mc.interactionManager.clickSlot(mc.player.currentScreenHandler.syncId, slot, button,
                    SlotActionType.valueOf(p.has("action") ? p.get("action").getAsString() : "PICKUP"), mc.player);
                return Map.of("sent", true);
            }
            case "client.screenshot": {
                String filename = p.has("filename") ? p.get("filename").getAsString() : "enswright-" + System.currentTimeMillis() + ".png";
                if (!filename.matches("[A-Za-z0-9_.-]+\\.png")) throw new IllegalArgumentException("Use a simple PNG filename");
                // Capture synchronously on render thread, so returned path already exists.
                Path folder = mc.runDirectory.toPath().resolve("screenshots"); Files.createDirectories(folder);
                Path file = folder.resolve(filename);
                try (var image = ScreenshotRecorder.takeScreenshot(mc.getFramebuffer())) { image.writeTo(file); }
                return Map.of("path", file.toAbsolutePath().toString(), "source", "real-framebuffer");
            }
            case "events": return Map.of("events", new ArrayList<>(events), "latest", sequence);
            case "report": return Map.of("backend", "client", "events", new ArrayList<>(events), "state", handle("client.state", new JsonObject()),
                "limits", List.of("Chat/game/actionbar/title/subtitle captured; bossbar, sound, particle and scoreboard packet arrival observed", "Screenshots need a functioning graphics context"));
            default: throw new UnsupportedOperationException(method);
        }
    }
}
