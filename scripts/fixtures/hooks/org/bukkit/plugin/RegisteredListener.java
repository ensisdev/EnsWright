package org.bukkit.plugin;
public class RegisteredListener { public static class Plugin {public String getName(){return "FixturePlugin";}} public Plugin getPlugin(){return new Plugin();} public void callEvent(Object event){if(event==null)throw new IllegalStateException("expected");} }
