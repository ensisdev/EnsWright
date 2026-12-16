package dev.ensisdev.enswright.agent;

import com.google.gson.Gson;
import jdk.jfr.*;
import net.bytebuddy.agent.builder.AgentBuilder;
import net.bytebuddy.asm.Advice;
import net.bytebuddy.description.type.TypeDescription;
import net.bytebuddy.dynamic.DynamicType;
import net.bytebuddy.utility.JavaModule;
import java.lang.instrument.Instrumentation;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import static net.bytebuddy.matcher.ElementMatchers.*;
import static dev.ensisdev.enswright.agent.HookRuntime.*;

/** Explicit opt-in instrumentation. No SQL, cache keys, packet payloads or world mutation. */
public final class AutoHooks {
    public static com.sun.net.httpserver.HttpServer control;
    public static String controlToken;
    public static int controlPort;

    public static void install(Instrumentation instrumentation) throws Exception {
        String configuration=System.getProperty("enswright.hooks","");
        if(configuration.isBlank())return;
        TreeSet<String> requested=new TreeSet<>(Arrays.asList(configuration.split(",")));
        if(!ALLOWED.containsAll(requested))throw new IllegalArgumentException("Unknown EnsWright hook category: "+requested);
        enabled=Set.copyOf(requested);
        maximum=Long.parseLong(System.getProperty("enswright.hooks.maxEvents","200000"));
        if(maximum<1 || maximum>500000)throw new IllegalArgumentException("maxEvents must be 1..500000");
        statusPath=Path.of(System.getProperty("enswright.hooks.status","hooks-status.json")).toAbsolutePath();
        String path=System.getProperty("enswright.hooks.jfr");
        if(path!=null){
            recordingPath=Path.of(path).toAbsolutePath();
            recording=new Recording(Configuration.getConfiguration("profile"));
            recording.setName("EnsWright automatic hooks");recording.setMaxSize(64*1024*1024);recording.setMaxAge(Duration.ofMinutes(5));
            for(Class<? extends Event> cls:List.of(Database.class,Cache.class,Listener.class,Task.class,Packet.class,World.class,Region.class,Client.class,Summary.class))recording.enable(cls).withThreshold(Duration.ZERO).withStackTrace();
            Files.createDirectories(recordingPath.getParent());recording.setDestination(recordingPath);recording.setDumpOnExit(true);recording.start();
        }
        for(String category:requested){
            net.bytebuddy.matcher.ElementMatcher.Junction<TypeDescription> types=switch(category){
                case "jdbc" -> hasSuperType(named("java.sql.Statement")).and(not(isInterface()));
                case "cache" -> nameStartsWith("com.github.benmanes.caffeine.cache.").or(nameStartsWith("com.google.common.cache."));
                case "listener" -> named("org.bukkit.plugin.RegisteredListener");
                case "task" -> nameStartsWith("org.bukkit.craftbukkit.").and(nameEndsWith(".scheduler.CraftTask")).or(nameStartsWith("io.papermc.paper.threadedregions.scheduler.").and(hasSuperType(named("io.papermc.paper.threadedregions.scheduler.ScheduledTask"))));
                case "packet" -> named("net.minecraft.network.PacketEncoder").or(named("net.minecraft.network.PacketDecoder"));
                case "world" -> named("net.minecraft.server.level.ServerLevel");
                case "region" -> named("io.papermc.paper.threadedregions.TickRegions$ConcreteRegionTickHandle");
                case "client" -> named("net.minecraft.client.renderer.GameRenderer").or(named("net.minecraft.client.render.GameRenderer")).or(named("net.minecraft.class_757"));
                default -> throw new IllegalArgumentException(category);
            };
            net.bytebuddy.matcher.ElementMatcher.Junction<net.bytebuddy.description.method.MethodDescription> methods=switch(category){
                case "jdbc" -> nameStartsWith("execute");
                case "cache" -> named("getIfPresent").and(takesArguments(1)).and(not(returns(void.class)));
                case "listener" -> named("callEvent").and(takesArguments(1));
                case "task" -> named("run").and(takesArguments(0)).or(named("accept").and(takesArguments(1)));
                case "packet" -> named("encode").and(takesArguments(3)).or(named("decode").and(takesArguments(3)));
                case "world" -> named("tick").and(takesArguments(1));
                case "region" -> named("tickRegion");
                case "client" -> named("render").or(named("method_3192")).and(takesArguments(2)).and(returns(void.class));
                default -> throw new IllegalArgumentException(category);
            };
            Class<?> advice=switch(category){case "jdbc" -> JdbcAdvice.class;case "cache" -> CacheAdvice.class;case "listener" -> ListenerAdvice.class;case "task" -> TaskAdvice.class;case "packet" -> PacketAdvice.class;case "world" -> WorldAdvice.class;case "region" -> RegionAdvice.class;default -> ClientAdvice.class;};
            final var selected=methods.and(isMethod()).and(not(isAbstract())).and(not(isNative())).and(not(isBridge()));
            new AgentBuilder.Default().ignore(nameStartsWith("dev.ensisdev.enswright.agent.").or(nameStartsWith("net.bytebuddy.")))
                .with(new AgentBuilder.Listener.Adapter(){
                    @Override public void onTransformation(TypeDescription type,ClassLoader loader,JavaModule module,boolean loaded,DynamicType dynamic){
                        if(type.getDeclaredMethods().filter(selected).isEmpty())return;
                        Set<String> set=TRANSFORMED.computeIfAbsent(category,k->ConcurrentHashMap.newKeySet());if(set.size()<2048)set.add(type.getName());
                    }
                    @Override public void onError(String type,ClassLoader loader,JavaModule module,boolean loaded,Throwable error){
                        FAILURES.incrementAndGet();if(ERRORS.size()<100)ERRORS.add(category+":"+type+":"+error.getClass().getSimpleName()+":"+String.valueOf(error.getMessage()).substring(0,Math.min(300,String.valueOf(error.getMessage()).length())));
                    }
                }).type(types).transform((builder,type,loader,module,domain)->builder.visit(Advice.to(advice).on(selected))).installOn(instrumentation);
        }
        controlToken=java.util.UUID.randomUUID().toString()+java.util.UUID.randomUUID();
        control=com.sun.net.httpserver.HttpServer.create(new java.net.InetSocketAddress("127.0.0.1",0),0);controlPort=control.getAddress().getPort();
        control.createContext("/snapshot",exchange->{
            int code=400;String body="{\"error\":\"invalid request\"}";
            try{
                String actual=exchange.getRequestHeaders().getFirst("Authorization");
                if(!"POST".equals(exchange.getRequestMethod()) || !exchange.getRequestURI().getPath().equals("/snapshot"))code=405;
                else if(actual==null || !java.security.MessageDigest.isEqual(actual.getBytes(java.nio.charset.StandardCharsets.UTF_8),("Bearer "+controlToken).getBytes(java.nio.charset.StandardCharsets.UTF_8)))code=401;
                else if(recording==null || recording.getState()!=RecordingState.RUNNING){code=409;body="{\"error\":\"recording not running\"}";}
                else{
                    Path target=recordingPath.resolveSibling("hooks-checkpoint.jfr");Path temporary=recordingPath.resolveSibling("hooks-checkpoint.tmp.jfr");
                    recording.dump(temporary);Files.move(temporary,target,StandardCopyOption.REPLACE_EXISTING);code=200;body="{\"snapshot\":true}";
                }
            }catch(Throwable error){code=500;body="{\"error\":\"snapshot failed\"}";}
            byte[] bytes=body.getBytes(java.nio.charset.StandardCharsets.UTF_8);exchange.getResponseHeaders().set("Content-Type","application/json");exchange.sendResponseHeaders(code,bytes.length);try(var stream=exchange.getResponseBody()){stream.write(bytes);}exchange.close();
        });
        control.setExecutor(java.util.concurrent.Executors.newSingleThreadExecutor(r->{Thread t=new Thread(r,"enswright-hook-control");t.setDaemon(true);return t;}));
        // Start HttpServer from a daemon parent so its dispatcher cannot keep the JVM alive.
        Thread starter=new Thread(control::start,"enswright-control-start");starter.setDaemon(true);starter.start();starter.join();
        writeStatus("running");
        Thread reporter=new Thread(()->{while(!closed){try{Thread.sleep(1000);}catch(InterruptedException stop){return;}if(!closed)writeStatus("running");}},"enswright-hooks-status");
        reporter.setDaemon(true);reporter.start();
        Runtime.getRuntime().addShutdownHook(new Thread(AutoHooks::finish,"enswright-hooks-shutdown"));
    }
    public static synchronized void writeStatus(String state){
        if(closed && state.equals("running"))return;
        try{
            Map<String,Object> report=new LinkedHashMap<>();report.put("schema","enswright.hook-status/v1");report.put("control",Map.of("port",controlPort,"token",controlToken));report.put("state",state);report.put("enabled",enabled);report.put("transformed",TRANSFORMED);report.put("observed",OBSERVED);report.put("limited",LIMITED.get());report.put("failures",FAILURES.get());report.put("errors",ERRORS);report.put("max_events",maximum);report.put("retention","JFR rolling window: at most 64MiB / 5min; not a full-lifetime log");report.put("limits",List.of("Class transformation is not production behavior acceptance","Missing observations are unmeasured, not zero cost","Instrumentation adds overhead; compare control runs","Unknown forks/remapped internals may not match"));
            Files.createDirectories(statusPath.getParent());Path tmp=statusPath.resolveSibling(statusPath.getFileName()+".tmp");Files.writeString(tmp,new Gson().toJson(report),StandardCharsets.UTF_8);Files.move(tmp,statusPath,StandardCopyOption.REPLACE_EXISTING);
        }catch(Throwable error){System.err.println("EnsWright hook status: "+error.getClass().getSimpleName());}
    }
    public static synchronized void finish(){
        if(closed)return;closed=true;if(control!=null)control.stop(0);
        try{Summary s=new Summary();s.observed=OBSERVED.values().stream().mapToLong(AtomicLong::get).sum();s.limited=LIMITED.get();s.failures=FAILURES.get();s.state="closed";s.commit();// The JFR JVM shutdown hook is the sole destination writer. Do not
            // concurrently stop/close/dump here: that can truncate its exit dump.
            // The controller waits for process exit before reading the destination.
}
        catch(Throwable error){FAILURES.incrementAndGet();if(ERRORS.size()<100)ERRORS.add("recording:"+error.getClass().getName());}
        finally{writeStatus("closed");}
    }
    public static class JdbcAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target,@Advice.Origin("#m") String name){return begin("jdbc",target,name);}
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Thrown Throwable error){end(e,error);}
    }
    public static class CacheAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target){return begin("cache",target,"getIfPresent");}
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Return(typing=net.bytebuddy.implementation.bytecode.assign.Assigner.Typing.DYNAMIC) Object value,@Advice.Thrown Throwable error){
            if(e instanceof Cache c && error==null){c.hits=value==null?0:1;c.misses=value==null?1:0;}end(e,error);
        }
    }
    public static class ListenerAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target,@Advice.Argument(0) Object event){return begin("listener",target,label(event));}
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Thrown Throwable error){end(e,error);}
    }
    public static class TaskAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target){return begin("task",target,"run");}
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Thrown Throwable error){end(e,error);}
    }
    public static class PacketAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target,@Advice.Origin("#m") String method,@Advice.Argument(1) Object input,@Advice.Argument(2) Object output){
            Measurement e=begin("packet",target,method);if(e instanceof Packet p){p.direction=method.equals("encode")?"outbound":"inbound";p.target=method.equals("encode")?output:input;Object n=invoke(p.target,method.equals("encode")?"writerIndex":"readerIndex");p.initial=n instanceof Number?((Number)n).intValue():-1;p.packets=method.equals("encode")?1:output instanceof List?((List<?>)output).size():-1;p.scope="codec body bytes, excluding unobserved compression/encryption/framing; no player identity";}return e;
        }
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Argument(2) Object output,@Advice.Thrown Throwable error){
            if(e instanceof Packet p){Object n=invoke(p.target,p.direction.equals("outbound")?"writerIndex":"readerIndex");p.bytesMeasured=p.initial>=0 && n instanceof Number;p.bytes=p.bytesMeasured?Math.max(0,((Number)n).intValue()-p.initial):0;if(p.direction.equals("inbound"))p.packets=output instanceof List && p.packets>=0?Math.max(0,((List<?>)output).size()-p.packets):0;if(error!=null)p.packets=0;}end(e,error);
        }
    }
    public static class WorldAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target){return begin("world",target,"tick");}
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Thrown Throwable error){end(e,error);}
    }
    public static class RegionAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target){return begin("region",target,"tickRegion");}
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Thrown Throwable error){end(e,error);}
    }
    public static class ClientAdvice {
        @Advice.OnMethodEnter(suppress=Throwable.class) public static Measurement enter(@Advice.This Object target){return begin("client",target,"render");}
        @Advice.OnMethodExit(onThrowable=Throwable.class,suppress=Throwable.class) public static void exit(@Advice.Enter Measurement e,@Advice.Thrown Throwable error){end(e,error);}
    }
}
