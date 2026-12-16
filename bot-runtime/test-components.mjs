import test from 'node:test';import assert from 'node:assert/strict';import {componentText} from './components.mjs';
test('legacy JSON literal title loses its encoding quotes',()=>assert.equal(componentText('"EnsWright Market"'),'EnsWright Market'));
test('structured components and arrays remain readable',()=>assert.equal(componentText({text:'A',extra:[{text:'B'}]}),'AB'));
test('invalid JSON is retained as received',()=>assert.equal(componentText('{invalid'),'{invalid'));
test('NBT-like wrapped strings decode',()=>assert.equal(componentText({type:'string',value:'"Menu"'}),'Menu'));

import {clickWithConfirmation} from './click.mjs';
test('unconfirmed clicks require explicit opt-in and remain unconfirmed', async () => {
  const bot = {clickWindow: async () => {throw new Error("Server didn't respond to transaction for clicking on slot 13 on window with id 1.");}};
  await assert.rejects(clickWithConfirmation(bot, 13, 0, 0));
  assert.equal((await clickWithConfirmation(bot, 13, 0, 0, true)).confirmation, 'timed-out');
});
test('actual transaction rejection cannot be suppressed', async () => {
  const bot = {clickWindow: async () => {throw new Error('Server rejected transaction for clicking on slot 13');}};
  await assert.rejects(clickWithConfirmation(bot, 13, 0, 0, true));
});
