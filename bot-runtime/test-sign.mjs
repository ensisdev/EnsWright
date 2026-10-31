import test from 'node:test';
import assert from 'node:assert/strict';
import {simplifyNbt, renderComponent, signLines} from './sign.mjs';

const probeSign = {
  type: 'compound', name: '', value: {
    id: {type: 'string', value: 'minecraft:sign'},
    front_text: {type: 'compound', value: {
      messages: {type: 'list', value: {type: 'string', value: [
        '{"translate":"key.freecam.toggle"}', '{"translate":"menu.options"}',
        '{"translate":"emg.unknown.0123456789abcdef"}', '{"text":"a1b2c3d4e5f60718"}']}},
      color: {type: 'string', value: 'black'}}},
  },
};

test('NBT compounds and string lists simplify to plain values', () => {
  const simple = simplifyNbt(probeSign);
  assert.equal(simple.id, 'minecraft:sign');
  assert.equal(simple.front_text.messages.length, 4);
});
test('a client without the mod echoes the raw key and its own vanilla translation', () => {
  assert.deepEqual(signLines(simplifyNbt(probeSign), {'menu.options': 'Options...'}),
    ['key.freecam.toggle', 'Options...', 'emg.unknown.0123456789abcdef', 'a1b2c3d4e5f60718']);
});
test('a client with the mod resource translates the mod key', () => {
  assert.equal(signLines(simplifyNbt(probeSign), {'menu.options': 'Options...', 'key.freecam.toggle': 'Toggle Freecam'})[0], 'Toggle Freecam');
});
test('fallback is used before the raw key and extra parts are appended', () => {
  assert.equal(renderComponent({translate: 'x.missing', fallback: 'Fallback', extra: [{text: '!'}]}), 'Fallback!');
  assert.equal(renderComponent('plain text'), 'plain text');
});
test('compound messages (non-JSON NBT components) render too', () => {
  assert.deepEqual(signLines({front_text: {messages: [{translate: 'a'}, {text: 'b'}]}}, {a: 'A'}), ['A', 'b', '', '']);
});
test('translation lookup ignores inherited object keys', () => {
  assert.equal(renderComponent({translate: 'constructor'}, {}), 'constructor');
});

import {registerChannelName} from './protocol.mjs';
test('legacy clients register channels through REGISTER, modern ones through minecraft:register', () => {
  assert.equal(registerChannelName('1.8.8'), 'REGISTER');
  assert.equal(registerChannelName('1.12.2'), 'REGISTER');
  assert.equal(registerChannelName('1.13.2'), 'minecraft:register');
  assert.equal(registerChannelName('1.21.4'), 'minecraft:register');
  assert.equal(registerChannelName('26.1'), 'minecraft:register');
});
