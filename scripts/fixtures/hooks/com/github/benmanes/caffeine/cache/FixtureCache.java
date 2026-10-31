package com.github.benmanes.caffeine.cache;
public class FixtureCache { public Object getIfPresent(Object key){return key.equals("hit")?"secret-cache-value":null;} }
