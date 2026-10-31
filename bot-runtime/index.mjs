import {clickWithConfirmation} from './click.mjs';
import {componentText as text} from './components.mjs';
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
async function handle(method, p) {
  switch (method) {
    case 'capabilities': return {backend: 'bot', supportedVersions: mcProtocol.supportedVersions || [], operations: ['capabilities', 'scenario.begin', 'bot.create', 'bot.disconnect',
      'player.list', 'player.command', 'player.messages', 'player.state', 'inventory.snapshot', 'inventory.click', 'inventory.close',
      'player.look', 'player.move', 'events', 'report'], limits: ['No visual rendering or resource-pack fidelity', 'Local lab connections only']};
    case 'scenario.begin': scenario = p.name; return {scenario};
    case 'bot.create': {
      if (!/^[A-Za-z0-9_]{1,16}$/.test(p.name) || bots.has(p.name)) throw new Error('Invalid or duplicate bot name');
      if (bots.size >= 128) throw new Error('Bot limit reached');
      const host = p.host || '127.0.0.1';
      if (!['127.0.0.1', 'localhost', '::1'].includes(host)) throw new Error('Use a local lab server');
      const bot = mineflayer.createBot({host, port: p.port, username: p.name, auth: 'offline', version: p.version || '1.21.4', hideErrors: true});
      const entry = {bot, messages: [], connected: false}; bots.set(p.name, entry);
      bot.on('messagestr', text => { if (entry.messages.length === 1000) entry.messages.shift(); entry.messages.push(text); record('message', {player: p.name, text}); });
      bot.on('windowOpen', () => record('inventory.open', {player: p.name, inventory: snapshot(entry)}));
      bot.on('windowClose', () => record('inventory.close', {player: p.name}));
      bot.on('end', reason => { entry.connected = false; record('player.disconnect', {player: p.name, reason}); });
      bot.on('error', error => record('bot.error', {player: p.name, message: String(error)}));
      try {
        await new Promise((resolve, reject) => {
          const timer = setTimeout(() => finish(new Error('Bot login timed out')), 20000);
          function finish(error) { clearTimeout(timer); bot.off('spawn', spawned); bot.off('kicked', kicked); bot.off('error', failed); error ? reject(error) : resolve(); }
          function spawned() { entry.connected = true; finish(); }
          function kicked(reason) { finish(new Error('Kicked: ' + JSON.stringify(reason))); }
          function failed(error) { finish(error); }
          bot.once('spawn', spawned); bot.once('kicked', kicked); bot.once('error', failed);
        });
      } catch (error) { bot.quit(); bots.delete(p.name); throw error; }
      return {name: p.name, connected: true};
    }
    case 'bot.disconnect': { const entry = get(p); entry.bot.quit(); bots.delete(p.player); return true; }
    case 'player.list': return [...bots.entries()].map(([name, e]) => ({name, connected: e.connected}));
    case 'player.command': get(p).bot.chat('/' + p.command.replace(/^\//, '')); return {sent: true};
    case 'player.messages': { const e = get(p); const messages = e.messages; e.messages = []; return messages; }
    case 'player.state': { const e = get(p); return {connected: e.connected, health: e.bot.health, food: e.bot.food,
      position: e.bot.entity?.position, gameMode: e.bot.game?.gameMode}; }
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
