// A tiny offline server that speaks the real 1.16.5 protocol; it contains no Minecraft code, so no EULA is involved.
// Faults: /swarm start never stops spawning, /ledger throws in the console. Harmless: /party spawns a crowd that leaves.
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import readline from 'node:readline';
const require = createRequire(pathToFileURL(process.argv[3] + '/index.mjs'));
const mc = require('minecraft-protocol'), version = '1.16.5';
const data = createRequire(require.resolve('minecraft-protocol'))('minecraft-data')(version);
const server = mc.createServer({'online-mode': false, version, host: '127.0.0.1', port: Number(process.argv[2]), motd: 'fixture', maxPlayers: 5});
const players = new Map(), entities = new Map();
let nextId = 1000, age = 0;
const everyone = (name, packet) => { for (const client of players.values()) client.write(name, packet); };
const chat = (client, text) => client.write('chat', {message: JSON.stringify({text}), position: 0, sender: '0'});
const place = (client, x, y, z) => client.write('position', {x, y, z, yaw: 0, pitch: 0, flags: 0, teleportId: 1});
const spawnPacket = (id, x) => ({entityId: id, entityUUID: `00000000-0000-4000-8000-${String(id).padStart(12, '0')}`, type: data.entitiesByName.bat.id,
  x, y: 64, z: 0, yaw: 0, pitch: 0, headPitch: 0, velocity: {x: 0, y: 0, z: 0}});
function spawn(count) {
  const made = [];
  for (let i = 0; i < count; i++) { const id = nextId++; entities.set(id, i % 8); made.push(id); everyone('spawn_entity_living', spawnPacket(id, i % 8)); }
  return made;
}
const commands = {
  swarm(client, args) {
    if (args[0] !== 'start') return chat(client, 'Usage: /swarm <start|status>');
    setInterval(() => { if (entities.size < 2000) spawn(6); }, 100);
  },
  party(client) {
    const guests = spawn(60);
    setTimeout(() => { guests.forEach(id => entities.delete(id)); everyone('entity_destroy', {entityIds: guests}); }, 1200);
    chat(client, 'The party has started');
  },
  ledger(client) {
    console.log('[12:00:00 ERROR]: Could not pass event PlayerCommandEvent to Ledger\njava.lang.IllegalStateException: ledger is closed\n\tat demo.ledger.Book.write(Book.java:12)');
    chat(client, 'Saved');
  },
  halt() { console.log('fatal: out of storage'); process.exit(3); },
};
server.on('playerJoin', client => {
  players.set(client.username, client);
  client.write('login', {...data.loginPacket, entityId: client.id, gameMode: 0, previousGameMode: 255, maxPlayers: 5, viewDistance: 2});
  client.write('update_health', {health: 20, food: 20, foodSaturation: 5});
  client.write('declare_commands', {rootIndex: 0, nodes: [
    {flags: {command_node_type: 0}, children: Object.keys(commands).map((_, i) => i + 1)},
    ...Object.keys(commands).map(name => ({flags: {command_node_type: 1, has_command: 1}, children: [], extraNodeData: {name}}))]});
  place(client, 0, 64, 0);
  for (const [id, x] of entities) client.write('spawn_entity_living', spawnPacket(id, x));
  client.on('chat', ({message}) => { const [name, ...args] = message.slice(1).split(' '); if (message[0] === '/' && commands[name]) commands[name](client, args); });
  client.on('end', () => players.delete(client.username));
  client.on('error', () => {});
});
setInterval(() => { age += 20; everyone('update_time', {age: [0, age], time: [0, age]}); }, 1000);
server.on('listening', () => console.log('Done (0.1s)! For help, type "help"'));
for await (const line of readline.createInterface({input: process.stdin})) {
  if (line === 'stop') process.exit(0);
  const [verb, who, ...at] = line.split(' ');
  if (verb === 'tp' && players.has(who)) place(players.get(who), ...at.map(Number));
}
