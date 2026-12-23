import test from 'node:test';
import assert from 'node:assert/strict';
import {listCommands} from './commands.mjs';

const node = (type, name, children = [], redirectNode) => ({flags: {command_node_type: type}, extraNodeData: name && {name}, children, redirectNode});
test('command trees become names, literal words and argument shapes', () => {
  const tree = {rootIndex: 0, nodes: [node(0, null, [1, 5]), node(1, 'pay', [2, 4]), node(2, 'player', [3]), node(2, 'amount'), node(1, 'help'), node(1, 'p', [], 1)]};
  const [pay, alias] = listCommands(tree);
  assert.deepEqual(pay, {name: 'pay', words: ['help'], shapes: ['<player> <amount>', 'help']});
  assert.deepEqual(alias.shapes, pay.shapes);
});
test('a tree that points back at itself ends', () => {
  const loop = {rootIndex: 0, nodes: [node(0, null, [1]), node(1, 'execute', [2]), node(1, 'run', [2])]};
  assert.equal(listCommands(loop)[0].shapes[0], 'run run run run');
});
test('no tree means no commands', () => assert.deepEqual(listCommands(null), []));
