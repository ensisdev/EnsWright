import {clickWithConfirmation} from './click.mjs';
import {componentText as text} from './components.mjs';
import {simplifyNbt, signLines, positionKey} from './sign.mjs';
import {registerChannelName} from './protocol.mjs';
import mineflayer from 'mineflayer';
import mcProtocol from 'minecraft-protocol';
import readline from 'node:readline';

const bots = new Map();
const encode = value => JSON.stringify(value, (_key, field) => typeof field === 'bigint' ? field.toString() : field);
const journal = [];
let sequence = 0, scenario = 'interactive';
function record(type, data) {
  if (journal.length === 10000) journal.shift();
  journal.push({seq: ++sequence, scenario, source: 'protocol-bot', type, data});
}
function get(p) {
  const entry = bots.get(p.player);
  if (!entry) throw new Error(`Unknown bot: ${p.player}`);
  return entry;
}

function snapshot(entry) {
  const window = entry.bot.currentWindow;
  const inventory = window || entry.bot.inventory;
  return {title: text(window?.title), titleComponent: window?.title || null,
    size: inventory.slots.length, source: 'protocol-bot', windowId: inventory.id,
    items: inventory.slots.flatMap((item, slot) => item ? [{slot, material: item.name, amount: item.count,
      name: text(item.customName || item.displayName), components: item.components || null}] : []),
    slotScope: 'full protocol window including player inventory'};
}
const CHANNEL = /^[a-z0-9_.-]+:[a-z0-9_./-]+$/;
function validChannels(channels) {
  if (channels == null) return [];
  if (!Array.isArray(channels) || channels.length > 64 || !channels.every(c => typeof c === 'string' && c.length <= 128 && CHANNEL.test(c)))
    throw new Error('channels must be up to 64 namespaced identifiers');
  return channels;
}
function registerChannels(bot, channels) {
  if (channels.length) bot._client.write('custom_payload', {channel: registerChannelName(bot.version), data: Buffer.from(channels.join('\0'), 'utf8')});
}
async function createBot(p) {
  if (!/^[A-Za-z0-9_]{1,16}$/.test(p.name) || bots.has(p.name)) throw new Error('Invalid or duplicate bot name');
  if (bots.size >= 128) throw new Error('Bot limit reached');
  const host = p.host || '127.0.0.1';
  if (!['127.0.0.1', 'localhost', '::1'].includes(host)) throw new Error('Use a local lab server');
  if (p.brand != null && !(typeof p.brand === 'string' && /^[\x20-\x7e]{1,64}$/.test(p.brand))) throw new Error('brand must be 1..64 printable ASCII characters');
  const channels = validChannels(p.channels);
  const options = {host, port: p.port, username: p.name, auth: 'offline', version: p.version || '1.21.4', hideErrors: true};
  if (p.brand != null) options.brand = p.brand;
  // Handshake hostname only (proxy forced-host routing); the TCP connection still goes to the loopback host.
  if (p.virtualHost != null) {
    if (typeof p.virtualHost !== 'string' || !/^[a-z0-9.-]{1,64}$/.test(p.virtualHost)) throw new Error('virtualHost must be a lowercase hostname');
    options.fakeHost = p.virtualHost;
  }
  const bot = mineflayer.createBot(options);
  const entry = {bot, messages: [], connected: false, kick: null, signs: new Map(), signEditor: null}; bots.set(p.name, entry);
  bot.on('messagestr', text => { if (entry.messages.length === 1000) entry.messages.shift(); entry.messages.push(text); record('message', {player: p.name, text}); });
  bot.on('windowOpen', () => record('inventory.open', {player: p.name, inventory: snapshot(entry)}));
  bot.on('windowClose', () => record('inventory.close', {player: p.name}));
  bot.on('kicked', reason => { entry.kick = {reason: text(reason), raw: reason}; record('player.kicked', {player: p.name, reason: entry.kick.reason}); });
  bot.on('end', reason => { entry.connected = false; record('player.disconnect', {player: p.name, reason}); });
  bot.on('error', error => record('bot.error', {player: p.name, message: String(error)}));
  bot._client.on('tile_entity_data', packet => {
    const data = simplifyNbt(packet.nbtData);
    if (data && (data.front_text || data.back_text)) {
      if (entry.signs.size >= 64) entry.signs.delete(entry.signs.keys().next().value);
      entry.signs.set(positionKey(packet.location), data);
    }
  });
  bot._client.on('open_sign_entity', packet => {
    entry.signEditor = {location: packet.location, isFrontText: packet.isFrontText, openedAt: Date.now()};
    record('sign.open', {player: p.name, location: packet.location, isFrontText: packet.isFrontText});
  });
  try {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => finish(new Error('Bot login timed out')), p.timeoutMs || 20000);
      function finish(error) { clearTimeout(timer); bot.off('spawn', spawned); bot.off('kicked', kicked); bot.off('error', failed); error ? reject(error) : resolve(); }
      function spawned() { entry.connected = true; finish(); }
      function kicked(reason) { finish(new Error('Kicked: ' + JSON.stringify(reason))); }
      function failed(error) { finish(error); }
      bot.once('spawn', spawned); bot.once('kicked', kicked); bot.once('error', failed);
    });
  } catch (error) { bot.quit(); bots.delete(p.name); throw error; }
  registerChannels(bot, channels);
  record('bot.ready', {player: p.name, brand: options.brand || 'vanilla', channels});
  return {name: p.name, connected: true, brand: options.brand || 'vanilla', channels};
}
async function handle(method, p) {
  switch (method) {
    case 'capabilities': return {backend: 'bot', supportedVersions: mcProtocol.supportedVersions || [], operations: ['capabilities', 'scenario.begin', 'bot.create', 'bot.createMany', 'bot.disconnect',
      'bot.registerChannels', 'player.list', 'player.command', 'player.messages', 'player.state', 'inventory.snapshot', 'inventory.click', 'inventory.close',
      'player.look', 'player.move', 'sign.state', 'sign.respond', 'events', 'report'],
      limits: ['No visual rendering or resource-pack fidelity', 'Local lab connections only',
        'brand/channels emulate client declarations only; no Forge/Fabric mod-list handshake',
        'sign.respond renders components from a caller-supplied translation table, not a real client language']};
    case 'scenario.begin': scenario = p.name; return {scenario};
    case 'bot.create': return createBot(p);
    case 'bot.createMany': {
      if (!/^[A-Za-z0-9_]{1,12}$/.test(p.prefix || '') || !Number.isInteger(p.count) || p.count < 1 || p.count > 128 - bots.size)
        throw new Error('prefix (1..12 chars) and a count within the remaining bot budget are required');
      const started = Date.now();
      const results = await Promise.allSettled(Array.from({length: p.count}, (_, i) => new Promise(resolve => setTimeout(resolve, i * (p.staggerMs || 0)))
        .then(() => createBot({...p, name: p.prefix + i, timeoutMs: p.timeoutMs || 60000}))));
      return {elapsedMs: Date.now() - started,
        connected: results.flatMap(r => r.status === 'fulfilled' ? [r.value.name] : []),
        failed: results.flatMap((r, i) => r.status === 'rejected' ? [{name: p.prefix + i, error: String(r.reason)}] : [])};
    }
    case 'bot.registerChannels': { const e = get(p); const channels = validChannels(p.channels); registerChannels(e.bot, channels); record('bot.channels', {player: p.player, channels}); return {registered: channels}; }
    case 'sign.state': {
      const e = get(p);
      return {open: e.signEditor != null, editor: e.signEditor,
        content: e.signEditor ? e.signs.get(positionKey(e.signEditor.location)) || null : null};
    }
    case 'sign.respond': {
      const e = get(p);
      if (!e.signEditor) throw new Error('No sign editor is open for this bot');
      const {location, isFrontText} = e.signEditor;
      let lines;
      if (p.lines != null) {
        if (!Array.isArray(p.lines) || p.lines.length !== 4 || !p.lines.every(l => typeof l === 'string' && l.length <= 384)) throw new Error('lines must be four strings');
        lines = p.lines;
      } else {
        const translations = p.translations || {};
        if (typeof translations !== 'object' || Array.isArray(translations)) throw new Error('translations must be an object of key → text');
        lines = signLines(e.signs.get(positionKey(location)), translations, isFrontText);
      }
      e.bot._client.write('update_sign', {location, isFrontText, text1: lines[0], text2: lines[1], text3: lines[2], text4: lines[3]});
      e.signEditor = null;
      record('sign.respond', {player: p.player, location, lines});
      return {sent: true, lines};
    }
    case 'bot.disconnect': { const entry = get(p); entry.bot.quit(); bots.delete(p.player); return true; }
    case 'player.list': return [...bots.entries()].map(([name, e]) => ({name, connected: e.connected}));
    case 'player.command': get(p).bot.chat('/' + p.command.replace(/^\//, '')); return {sent: true};
    case 'player.messages': { const e = get(p); const messages = e.messages; e.messages = []; return messages; }
    case 'player.state': { const e = get(p); return {connected: e.connected, health: e.bot.health, food: e.bot.food,
      position: e.bot.entity?.position, gameMode: e.bot.game?.gameMode, kick: e.kick ? {reason: e.kick.reason} : null, signEditorOpen: e.signEditor != null}; }
    case 'inventory.snapshot': return snapshot(get(p));
    case 'inventory.click': {
      const e = get(p), modes = {PICKUP: 0, QUICK_MOVE: 1, SWAP: 2, CLONE: 3, THROW: 4, QUICK_CRAFT: 5, PICKUP_ALL: 6};
      if (!Number.isInteger(p.slot) || p.slot < 0 || p.slot >= (e.bot.currentWindow || e.bot.inventory).slots.length) throw new Error('Invalid slot');
      if (!((p.action || 'PICKUP') in modes)) throw new Error('Unsupported inventory action');
      return clickWithConfirmation(e.bot, p.slot, p.button || 0, modes[p.action || 'PICKUP'], p.allowUnconfirmed === true);
    }
    case 'inventory.close': { const e = get(p); if (e.bot.currentWindow) e.bot.closeWindow(e.bot.currentWindow); return true; }
    case 'player.look': { await get(p).bot.look(p.yaw * Math.PI / 180, p.pitch * Math.PI / 180, true); return true; }
    case 'player.move': {
      const e = get(p); const duration = p.ticks || 1;
      if (!['forward', 'back', 'left', 'right', 'jump', 'sneak', 'sprint'].includes(p.direction) || duration < 1 || duration > 1200) throw new Error('Invalid movement');
      e.bot.setControlState(p.direction, true);
      try { await e.bot.waitForTicks(duration); } finally { e.bot.setControlState(p.direction, false); }
      return {ticks: duration};
    }
    case 'events': return {events: journal.filter(row => row.seq > (p.after || 0)), latest: sequence,
      truncated: journal.length && (p.after || 0) < journal[0].seq - 1};
    case 'report': return {backend: 'bot', players: [...bots.keys()], journal};
    default: { const error = new Error(`Unsupported operation: ${method}`); error.code = 'UNSUPPORTED'; throw error; }
  }
}

const input = readline.createInterface({input: process.stdin});
let pending = Promise.resolve();
for await (const line of input) {
  pending = pending.then(async () => {
    let request;
    try {
      request = JSON.parse(line);
      const result = await handle(request.method, request.params || {});
      process.stdout.write('@enslab ' + encode({id: request.id, ok: true, result}) + '\n');
    } catch (error) {
      process.stdout.write('@enslab ' + encode({id: request?.id ?? null, ok: false,
        error: {code: error.code || 'BOT_ERROR', message: String(error)}}) + '\n');
    }
  });
}
await pending;
for (const {bot} of bots.values()) bot.quit();
