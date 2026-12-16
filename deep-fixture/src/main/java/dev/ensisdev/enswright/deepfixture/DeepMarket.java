package dev.ensisdev.enswright.deepfixture;
import java.util.*;
import org.bukkit.*;import org.bukkit.command.*;import org.bukkit.entity.Player;import org.bukkit.event.*;import org.bukkit.event.inventory.*;import org.bukkit.inventory.*;import org.bukkit.inventory.meta.ItemMeta;import org.bukkit.plugin.java.JavaPlugin;
/** Deliberately faulty acceptance fixture; never install on a production server. */
public final class DeepMarket extends JavaPlugin implements Listener {
 private final Map<UUID,Integer> balances=new HashMap<UUID,Integer>();
 public void onEnable(){saveDefaultConfig();getServer().getPluginManager().registerEvents(this,this);}
 private String title(Object view){try{return (String)InventoryView.class.getMethod("getTitle").invoke(view);}catch(Exception e){throw new IllegalStateException(e);}}
 public boolean onCommand(CommandSender sender,Command command,String label,String[] args){
  if(!(sender instanceof Player))return false;Player player=(Player)sender;
  if(command.getName().equals("deepreset")){balances.put(player.getUniqueId(),100);player.getInventory().clear();return true;}
  Inventory inventory=Bukkit.createInventory(null,27,"EnsDeep Market");ItemStack item=new ItemStack(Material.DIAMOND_SWORD);ItemMeta meta=item.getItemMeta();meta.setDisplayName("Price: 10");item.setItemMeta(meta);inventory.setItem(13,item);player.openInventory(inventory);return true;
 }
 @EventHandler public void click(InventoryClickEvent event){
  if(!title(event.getView()).equals("EnsDeep Market"))return;event.setCancelled(true);
  if(event.getRawSlot()!=13)return;Player player=(Player)event.getWhoClicked();int balance=balances.containsKey(player.getUniqueId())?balances.get(player.getUniqueId()):100;
  if(balance<10){player.sendMessage("Insufficient funds");return;}
  int charge=getConfig().getBoolean("duplicate-charge",true)?20:10;
  balances.put(player.getUniqueId(),balance-charge);player.getInventory().addItem(new ItemStack(Material.DIAMOND_SWORD));player.sendMessage("balance:"+(balance-charge));
 }
}
