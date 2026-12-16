package dev.ensisdev.enswright.agent;
import jdk.jfr.*;
import java.lang.reflect.Method;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
/** Bootstrap-visible, dependency-free state used from isolated game/driver classloaders. */
public final class HookRuntime {
    public static final ArrayBlockingQueue<Map<String,Object>> TRACE_EVENTS=new ArrayBlockingQueue<>(8192);
    public static final AtomicLong TRACE_DROPPED=new AtomicLong();
    public static final Set<String> ALLOWED = Set.of("jdbc","cache","listener","task","packet","world","region","client");
    public static final ThreadLocal<Map<String,String>> OWNERS = ThreadLocal.withInitial(HashMap::new);
    public static final ThreadLocal<Set<String>> ACTIVE = ThreadLocal.withInitial(HashSet::new);
    public static final ConcurrentMap<String,AtomicLong> OBSERVED = new ConcurrentHashMap<>();
    public static final ConcurrentMap<String,Set<String>> TRANSFORMED = new ConcurrentHashMap<>();
    public static final ConcurrentLinkedQueue<String> ERRORS = new ConcurrentLinkedQueue<>();
    public static final AtomicLong SEEN = new AtomicLong(), LIMITED = new AtomicLong(), FAILURES = new AtomicLong();
    public static long maximum=200000;
    public static volatile boolean closed;
    public static Recording recording;
    public static Path recordingPath,statusPath;
    public static Set<String> enabled=Set.of();

    public abstract static class Measurement extends Event {
        public String operation,owner,implementation,scope,outcome;
        public transient String category;
        public transient Object target;
        public transient int initial;
    }
    @Name("enswright.database.query") @Label("JDBC execution") @Category("EnsWright") @StackTrace(true)
    public static final class Database extends Measurement {}
    @Name("enswright.cache.lookup") @Label("Cache getIfPresent") @Category("EnsWright") @StackTrace(true)
    public static final class Cache extends Measurement { public String cacheName,counter_mode; public long hits,misses; }
    @Name("enswright.listener") @Label("Registered listener dispatch") @Category("EnsWright") @StackTrace(true)
    public static final class Listener extends Measurement {}
    @Name("enswright.task") @Label("Scheduled task body") @Category("EnsWright") @StackTrace(true)
    public static final class Task extends Measurement {}
    @Name("enswright.packet.codec") @Label("Packet codec body") @Category("EnsWright") @StackTrace(true)
    public static final class Packet extends Measurement { public String direction; public long bytes,packets; public boolean bytesMeasured; }
    @Name("enswright.world.tick") @Label("ServerLevel tick body") @Category("EnsWright") @StackTrace(true)
    public static final class World extends Measurement { public String world; }
    @Name("enswright.region.tick") @Label("Folia region tick body") @Category("EnsWright") @StackTrace(true)
    public static final class Region extends Measurement { public String region; }
    @Name("enswright.client.frame") @Label("Client render body") @Category("EnsWright") @StackTrace(true)
    public static final class Client extends Measurement {}
    @Name("enswright.hooks.summary") @Label("Instrumentation completeness") @Category("EnsWright")
    public static final class Summary extends Event { public long observed,limited,failures; public String state; }

    public static Object invoke(Object target,String name){
        if(target==null)return null;
        try{Method m=target.getClass().getMethod(name);m.trySetAccessible();return m.invoke(target);}catch(Throwable ignored){return null;}
    }
    public static String label(Object target){return target==null?"unknown":target.getClass().getName();}
    public static String text(Object value){return value==null?"unknown":String.valueOf(value).substring(0,Math.min(160,String.valueOf(value).length()));}
    public static String plugin(Object target){Object p=invoke(target,"getPlugin");if(p==null)p=invoke(target,"getOwner");if(p==null)p=invoke(target,"getOwningPlugin");return text(invoke(p,"getName"));}
    public static Measurement begin(String category,Object target,String operation){
        if(closed || ACTIVE.get().contains(category))return null;
        if(SEEN.incrementAndGet()>maximum){LIMITED.incrementAndGet();return null;}
        Measurement e=switch(category){case "jdbc" -> new Database();case "cache" -> new Cache();case "listener" -> new Listener();case "task" -> new Task();case "packet" -> new Packet();case "world" -> new World();case "region" -> new Region();default -> new Client();};
        if(!e.isEnabled())return null;
        ACTIVE.get().add(category);e.category=category;e.implementation=label(target);e.operation=operation;e.owner=OWNERS.get().getOrDefault("listener",OWNERS.get().getOrDefault("task","unknown"));
        e.scope="outermost same-category invocation per thread; elapsed wall duration";
        if(e instanceof Listener || e instanceof Task){e.owner=plugin(target);OWNERS.get().put(category,e.owner);e.scope="dispatch/task wrapper; does not prove user callback was invoked";}
        if(e instanceof Cache c){c.cacheName=label(target)+"@"+Integer.toHexString(System.identityHashCode(target));c.counter_mode="delta";}
        if(e instanceof World w)w.world=text(invoke(target,"dimension"));
        if(e instanceof Region r){r.region=label(target)+"@"+Integer.toHexString(System.identityHashCode(target));e.scope="region handle identity within one JVM; coordinates unavailable";}
        e.begin();return e;
    }
    public static void end(Measurement e,Throwable error){
        if(e==null)return;
        try{e.end();e.outcome=error==null?"ok":error.getClass().getName();e.commit();OBSERVED.computeIfAbsent(e.category,k->new AtomicLong()).incrementAndGet();}
        catch(Throwable ignored){FAILURES.incrementAndGet();}
        finally{ACTIVE.get().remove(e.category);OWNERS.get().remove(e.category);}
    }
}
