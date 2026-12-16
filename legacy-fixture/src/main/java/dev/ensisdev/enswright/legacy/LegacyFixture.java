package dev.ensisdev.enswright.legacy;
import org.bukkit.*;import org.bukkit.command.*;import org.bukkit.entity.Player;import org.bukkit.event.*;import org.bukkit.event.inventory.*;import org.bukkit.inventory.*;import org.bukkit.inventory.meta.ItemMeta;import org.bukkit.plugin.java.JavaPlugin;
public final class LegacyFixture extends JavaPlugin implements Listener {
 private String title(Object view){try{return (String)InventoryView.class.getMethod("getTitle").invoke(view);}catch(Exception error){throw new IllegalStateException(error);}}
 public void onEnable(){getServer().getPluginManager().registerEvents(this,this);}
 public boolean onCommand(CommandSender sender,Command command,String label,String[] args){if(!(sender instanceof Player))return false;Inventory inventory=Bukkit.createInventory(null,27,"EnsWright Market");ItemStack item=new ItemStack(Material.DIAMOND_SWORD);ItemMeta meta=item.getItemMeta();meta.setDisplayName("Buy sword");item.setItemMeta(meta);inventory.setItem(13,item);((Player)sender).openInventory(inventory);return true;}
 @EventHandler public void click(InventoryClickEvent event){if(!title(event.getView()).equals("EnsWright Market"))return;event.setCancelled(true);if(event.getRawSlot()==13){event.getWhoClicked().getInventory().addItem(new ItemStack(Material.DIAMOND_SWORD));event.getWhoClicked().sendMessage("Purchase accepted");}}
 @EventHandler public void close(InventoryCloseEvent event){if(title(event.getView()).equals("EnsWright Market"))event.getPlayer().sendMessage("Market closed");}
}
