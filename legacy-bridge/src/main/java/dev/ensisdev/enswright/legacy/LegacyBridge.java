package dev.ensisdev.enswright.legacy;
import org.bukkit.*;
import org.bukkit.entity.Player;
import org.bukkit.plugin.java.JavaPlugin;
import org.bukkit.event.*;
import org.bukkit.event.inventory.*;
import org.bukkit.event.player.*;
import org.bukkit.inventory.*;
import org.bukkit.inventory.meta.ItemMeta;
import com.google.gson.*;
import com.sun.net.httpserver.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import java.lang.management.ManagementFactory;

/** Bukkit 1.8 API, Java 8 bytecode. Every Bukkit action is scheduled on the primary thread. */
public final class LegacyBridge extends JavaPlugin implements Listener {
 private HttpServer http;private ExecutorService executor;private String token;private long sequence;private final List<Map<String,Object>> events=new ArrayList<Map<String,Object>>();private final Gson gson=new Gson();
 public static Map<String,Object> map(Object... pairs){Map<String,Object> m=new LinkedHashMap<String,Object>();for(int i=0;i<pairs.length;i+=2)m.put((String)pairs[i],pairs[i+1]);return m;}
 @Override public void onEnable(){
  try{
   // No Folia marker or global-thread fallback is supplied.
   try{Class.forName("io.papermc.paper.threadedregions.RegionizedServer");throw new IllegalStateException("Legacy Bukkit bridge does not support Folia ownership");}catch(ClassNotFoundException expected){}
   token=System.getenv("ENSWRIGHT_TOKEN");if(token==null||token.length()<16)throw new IllegalStateException("ENSWRIGHT_TOKEN required");
   int port=Integer.parseInt(System.getenv("ENSWRIGHT_PORT"));http=HttpServer.create(new InetSocketAddress("127.0.0.1",port),0);
   executor=Executors.newFixedThreadPool(2,r->{Thread t=new Thread(r,"enswright-legacy-rpc");t.setDaemon(true);return t;});http.setExecutor(executor);
   http.createContext("/rpc",exchange->{
    byte[] response;int code=200;
    try{
     String auth=exchange.getRequestHeaders().getFirst("Authorization");
     if(!"POST".equals(exchange.getRequestMethod())||auth==null||!MessageDigest.isEqual(auth.getBytes(StandardCharsets.UTF_8),("Bearer "+token).getBytes(StandardCharsets.UTF_8))){code=401;response="{}".getBytes(StandardCharsets.UTF_8);}
     else{
      ByteArrayOutputStream buffer=new ByteArrayOutputStream();byte[] block=new byte[4096];int count;try(InputStream in=exchange.getRequestBody()){while((count=in.read(block))!=-1){if(buffer.size()+count>1048576)throw new IllegalArgumentException("RPC body limit");buffer.write(block,0,count);}}
      JsonObject request=new JsonParser().parse(new String(buffer.toByteArray(),StandardCharsets.UTF_8)).getAsJsonObject();
      CompletableFuture<Map<String,Object>> future=new CompletableFuture<Map<String,Object>>();
      Bukkit.getScheduler().runTask(this,()->{if(future.isDone())return;try{future.complete(map("id",request.get("id"),"ok",true,"result",handle(request.get("method").getAsString(),request.has("params")?request.getAsJsonObject("params"):new JsonObject())));}catch(Throwable error){future.complete(map("id",request.get("id"),"ok",false,"error",map("code",error instanceof UnsupportedOperationException?"UNSUPPORTED":"RUNTIME_ERROR","message",error.toString())));}});
      try{response=gson.toJson(future.get(15,TimeUnit.SECONDS)).getBytes(StandardCharsets.UTF_8);}catch(TimeoutException timeout){future.cancel(false);throw timeout;}
     }
    }catch(Throwable error){code=400;response=gson.toJson(map("error",error.getClass().getName())).getBytes(StandardCharsets.UTF_8);}
    exchange.getResponseHeaders().set("Content-Type","application/json; charset=utf-8");exchange.sendResponseHeaders(code,response.length);try(OutputStream out=exchange.getResponseBody()){out.write(response);}exchange.close();
   });http.start();getServer().getPluginManager().registerEvents(this,this);getLogger().info("EnsWright legacy bridge ready");
  }catch(Exception error){throw new IllegalStateException(error);}
 }
 @Override public void onDisable(){if(http!=null)http.stop(0);if(executor!=null)executor.shutdownNow();}
 private static Object viewCall(Object view,String method){try{return org.bukkit.inventory.InventoryView.class.getMethod(method).invoke(view);}catch(Exception error){throw new IllegalStateException(error);}}
 private String text(JsonObject p,String key){return p.get(key).getAsString();}
 private Player player(JsonObject p){Player player=Bukkit.getPlayerExact(text(p,"player"));if(player==null)throw new IllegalArgumentException("Unknown player");return player;}
 private List<Map<String,Object>> items(Inventory inventory){List<Map<String,Object>> result=new ArrayList<Map<String,Object>>();for(int slot=0;slot<inventory.getSize();slot++){ItemStack item=inventory.getItem(slot);if(item==null||item.getType()==Material.AIR)continue;ItemMeta meta=item.hasItemMeta()?item.getItemMeta():null;result.add(map("slot",slot,"material",item.getType().name(),"amount",item.getAmount(),"name",meta!=null&&meta.hasDisplayName()?meta.getDisplayName():null));}return result;}
 private Object handle(String method,JsonObject p){
  if(!Bukkit.isPrimaryThread())throw new IllegalStateException("Primary thread required");
  switch(method){
   case "capabilities":return map("backend","legacy","operations",Arrays.asList("capabilities","scenario.begin","player.list","player.command","player.state","inventory.snapshot","inventory.close","console.command","events","metrics","report"),"limits",Arrays.asList("Java8/Bukkit1.8 API bridge; exact server builds still require acceptance","No JFR, arbitrary reflection, synthetic click or Folia ownership adapter","Tick interval is not MSPT; use protocol bots for vanilla input semantics"));
   case "scenario.begin":return map("name",p.has("name")?text(p,"name"):"interactive");
   case "player.list":{List<Object> out=new ArrayList<Object>();for(Player player:Bukkit.getOnlinePlayers())out.add(map("name",player.getName(),"uuid",player.getUniqueId().toString()));return out;}
   case "player.command":return map("executed",player(p).performCommand(text(p,"command")));
   case "console.command":return map("executed",Bukkit.dispatchCommand(Bukkit.getConsoleSender(),text(p,"command")));
   case "player.state":{Player player=player(p);return map("name",player.getName(),"world",player.getWorld().getName(),"x",player.getLocation().getX(),"y",player.getLocation().getY(),"z",player.getLocation().getZ(),"health",player.getHealth());}
   case "inventory.snapshot":{Player player=player(p);Object view=player.getOpenInventory();Inventory top=(Inventory)viewCall(view,"getTopInventory");return map("title",viewCall(view,"getTitle"),"size",top.getSize(),"items",items(top),"playerItems",items(player.getInventory()),"source","legacy-bukkit");}
   case "inventory.close":player(p).closeInventory();return map("closed",true);
   case "events":return map("events",new ArrayList<Map<String,Object>>(events),"sequence",sequence,"retention","last 10000 events");
   case "metrics":{Runtime r=Runtime.getRuntime();return map("heapUsedBytes",r.totalMemory()-r.freeMemory(),"heapMaxBytes",r.maxMemory(),"threadCount",ManagementFactory.getThreadMXBean().getThreadCount());}
   case "report":return map("backend","legacy","events",new ArrayList<Map<String,Object>>(events),"metrics",handle("metrics",new JsonObject()));
   default:throw new UnsupportedOperationException("Unsupported legacy operation: "+method);
  }
 }
 private void record(String type,Object data){if(events.size()>=10000)events.remove(0);events.add(map("seq",++sequence,"type",type,"data",data,"timeNs",System.nanoTime()));}
 @EventHandler(priority=EventPriority.MONITOR) public void opened(InventoryOpenEvent event){record("inventory.open",map("player",event.getPlayer().getName(),"title",viewCall(event.getView(),"getTitle")));}
 @EventHandler(priority=EventPriority.MONITOR) public void clicked(InventoryClickEvent event){record("inventory.click",map("player",event.getWhoClicked().getName(),"slot",event.getRawSlot(),"cancelled",event.isCancelled()));}
 @EventHandler(priority=EventPriority.MONITOR) public void closed(InventoryCloseEvent event){record("inventory.close",map("player",event.getPlayer().getName(),"title",viewCall(event.getView(),"getTitle")));}
 @EventHandler public void joined(PlayerJoinEvent event){record("player.join",event.getPlayer().getName());}
 @EventHandler public void quit(PlayerQuitEvent event){record("player.quit",event.getPlayer().getName());}
}
