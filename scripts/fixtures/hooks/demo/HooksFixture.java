package demo;
public class HooksFixture {
 public static void main(String[] args)throws Exception {
  var statement=new StatementImpl();if(statement.executeUpdate("secret-sql")!=7)throw new AssertionError();
  try{statement.execute("fail-secret-sql");throw new AssertionError();}catch(java.sql.SQLException expected){}
  var cache=new com.github.benmanes.caffeine.cache.FixtureCache();for(int i=0;i<3;i++)cache.getIfPresent("hit");cache.getIfPresent("miss");
  var listener=new org.bukkit.plugin.RegisteredListener();listener.callEvent(new Object());try{listener.callEvent(null);throw new AssertionError();}catch(IllegalStateException expected){}
  var task=new org.bukkit.craftbukkit.scheduler.CraftTask();task.run();if(task.calls!=1)throw new AssertionError();
  var buffer=new net.minecraft.network.FixtureBuffer();new net.minecraft.network.PacketEncoder().encode(null,new Object(),buffer);
  var out=new java.util.ArrayList<Object>();new net.minecraft.network.PacketDecoder().decode(null,buffer,out);if(out.size()!=1||buffer.read!=5||buffer.written!=5)throw new AssertionError();
  new net.minecraft.server.level.ServerLevel().tick(()->true);
  if(!new io.papermc.paper.threadedregions.TickRegions.ConcreteRegionTickHandle().tickRegion(1))throw new AssertionError();
  var renderer=new net.minecraft.client.renderer.GameRenderer();renderer.render(.5f,true);if(renderer.renders!=1)throw new AssertionError();
  var mapped=new net.minecraft.class_757();mapped.method_3192(new Object(),true);if(mapped.renders!=1)throw new AssertionError();
  System.out.println("behavior-preserved");
 }
}
