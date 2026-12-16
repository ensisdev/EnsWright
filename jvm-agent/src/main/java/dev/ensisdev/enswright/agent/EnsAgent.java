package dev.ensisdev.enswright.agent;

import net.bytebuddy.agent.builder.AgentBuilder;
import net.bytebuddy.asm.Advice;
import net.bytebuddy.matcher.ElementMatchers;
import java.lang.instrument.Instrumentation;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicLong;
import com.google.gson.Gson;

/** Opt-in, bounded method tracing. Use JMH/sampling for trustworthy performance comparisons. */
public final class EnsAgent {
    public static ArrayBlockingQueue<Map<String,Object>> EVENTS;
    public static AtomicLong DROPPED;
    public static volatile boolean running = true;

    public static void premain(String prefix, Instrumentation instrumentation) throws Exception {
        if (prefix == null || !prefix.matches("[A-Za-z_$][A-Za-z0-9_$.]*\\."))
            throw new IllegalArgumentException("Agent argument must be a package prefix ending in '.'");
        Path bootstrap=Files.createTempFile("enswright-bootstrap-", ".jar");
        try(InputStream in=EnsAgent.class.getResourceAsStream("/META-INF/enswright-bootstrap.jar")){
            if(in==null)throw new IllegalStateException("Missing EnsWright bootstrap helper");
            Files.copy(in,bootstrap,StandardCopyOption.REPLACE_EXISTING);
        }
        bootstrap.toFile().deleteOnExit();
        instrumentation.appendToBootstrapClassLoaderSearch(new java.util.jar.JarFile(bootstrap.toFile()));
        EVENTS=HookRuntime.TRACE_EVENTS;DROPPED=HookRuntime.TRACE_DROPPED;
        AutoHooks.install(instrumentation);
        if (!Boolean.parseBoolean(System.getProperty("enswright.trace.enabled", "true"))) return;
        Path output = Path.of(System.getProperty("enswright.trace.file", "method-trace.jsonl"));
        BufferedWriter writer = Files.newBufferedWriter(output, java.nio.charset.StandardCharsets.UTF_8);
        Thread consumer = new Thread(() -> {
            Gson gson = new Gson();
            try (writer) {
                while (running || !EVENTS.isEmpty()) {
                    var event = EVENTS.poll(250, TimeUnit.MILLISECONDS);
                    if (event != null) { writer.write(gson.toJson(event)); writer.newLine(); writer.flush(); }
                }
                writer.write(gson.toJson(Map.of("type", "summary", "dropped", DROPPED.get())));
                writer.newLine();
            } catch (Exception error) { System.err.println("EnsWright trace writer: " + error); }
        }, "enswright-trace-writer");
        consumer.setDaemon(true);
        consumer.start();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            running = false;
            try { consumer.join(2000); } catch (InterruptedException ignored) { Thread.currentThread().interrupt(); }
        }));
        new AgentBuilder.Default()
            .ignore(ElementMatchers.nameStartsWith("dev.ensisdev.enswright.agent."))
            .type(ElementMatchers.nameStartsWith(prefix))
            .transform((builder, type, loader, module, domain) -> builder.visit(Advice.to(Timing.class)
                .on(ElementMatchers.isMethod().and(ElementMatchers.not(ElementMatchers.isAbstract()))
                    .and(ElementMatchers.not(ElementMatchers.isNative())))))
            .installOn(instrumentation);
    }

    public static class Timing {
        @Advice.OnMethodEnter(suppress = Throwable.class)
        public static long enter() { return System.nanoTime(); }
        @Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
        public static void exit(@Advice.Origin String method, @Advice.Enter long start,
                                @Advice.Thrown Throwable error) {
            var event = new HashMap<String,Object>();
            event.put("method", method);
            event.put("elapsedNs", System.nanoTime() - start);
            event.put("thread", Thread.currentThread().getName());
            event.put("timeNs", start);
            if (error != null) event.put("error", error.getClass().getName());
            if (!HookRuntime.TRACE_EVENTS.offer(event)) HookRuntime.TRACE_DROPPED.incrementAndGet();
        }
    }
}
