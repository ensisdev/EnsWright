package dev.ensisdev.redstonetest.reference;
import java.util.*;import java.io.*;import org.bukkit.*;import org.bukkit.entity.Player;import org.bukkit.command.*;import org.bukkit.plugin.java.JavaPlugin;import org.bukkit.event.*;import org.bukkit.event.inventory.*;import org.bukkit.inventory.*;
/** Laboratory fixture. All faults are opt-in config switches. */
public final class ReferencePlugin extends JavaPlugin implements Listener {
 private final Map<UUID,Integer> balances=new HashMap<UUID,Integer>();private final Set<UUID> bars=new HashSet<UUID>();private int ticks;
 public void onEnable(){saveDefaultConfig();getServer().getPluginManager().registerEvents(this,this);getServer().getScheduler().runTaskTimer(this,()->ticks++,1,1);}
 public void onDisable(){getServer().getScheduler().cancelTasks(this);bars.clear();balances.clear();}
 public int balance(String name){Player p=Bukkit.getPlayerExact(name);return balances.containsKey(p.getUniqueId())?balances.get(p.getUniqueId()):100;}
 public int ticks(){return ticks;}
 public int retainedPlayers(){return balances.size();}
 public boolean onCommand(CommandSender sender,Command command,String label,String[] args){
  if(!(sender instanceof Player)){sender.sendMessage("player-required");return true;}Player p=(Player)sender;String action=args.length==0?"menu":args[0];
  if(action.equals("reset")){balances.put(p.getUniqueId(),100);p.getInventory().clear();p.sendMessage("reset:100");return true;}
  if(action.equals("balance")){p.sendMessage("balance:"+balance(p.getName()));return true;}
  if(action.equals("restricted")){p.sendMessage(p.hasPermission("redstonetest.admin")?"allowed":"denied");return true;}
  if(action.equals("save")){getConfig().set("saved-balance",balance(p.getName()));saveConfig();p.sendMessage("saved");return true;}
  if(action.equals("load")){balances.put(p.getUniqueId(),getConfig().getInt("saved-balance",100));p.sendMessage("loaded:"+balance(p.getName()));return true;}
  if(action.equals("task")){getServer().getScheduler().runTaskLater(this,()->p.sendMessage("task-complete"),3);return true;}
  if(action.equals("world")){p.getWorld().getBlockAt(0,90,0).setType(Material.STONE);p.teleport(new Location(p.getWorld(),0,91,0));p.sendMessage("world-ready");return true;}
  if(action.equals("hud")){p.setPlayerListName("RedstoneTester");p.sendMessage("hud-ready");return true;}
  if(action.equals("work")){long total=0;for(int i=0;i<(getConfig().getBoolean("slow-work")?1000000:1000);i++)total+=i;p.sendMessage("work:"+total);return true;}
  Inventory inv=Bukkit.createInventory(null,27,"Redstone Reference");inv.setItem(13,new ItemStack(Material.DIAMOND_SWORD));p.openInventory(inv);return true;
 }
 private String title(Object view){try{return (String)InventoryView.class.getMethod("getTitle").invoke(view);}catch(Exception e){throw new IllegalStateException(e);}}
 @EventHandler public void click(InventoryClickEvent e){if(!title(e.getView()).equals("Redstone Reference"))return;e.setCancelled(true);if(e.getRawSlot()!=13)return;Player p=(Player)e.getWhoClicked();int b=balance(p.getName());if(b<10){p.sendMessage("insufficient");return;}if(p.getInventory().firstEmpty()<0){p.sendMessage("inventory-full");return;}int charge=getConfig().getBoolean("double-charge")?20:10;balances.put(p.getUniqueId(),b-charge);p.getInventory().addItem(new ItemStack(Material.DIAMOND_SWORD));p.sendMessage("balance:"+(b-charge));}
 @EventHandler public void close(InventoryCloseEvent e){if(title(e.getView()).equals("Redstone Reference"))e.getPlayer().sendMessage("menu-closed");}
 @EventHandler public void quit(org.bukkit.event.player.PlayerQuitEvent e){if(!getConfig().getBoolean("retain-player"))balances.remove(e.getPlayer().getUniqueId());}
}
