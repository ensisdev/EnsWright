// Reads the command tree a server sends to each player (packet declare_commands).
export function listCommands(packet) {
  const nodes = packet?.nodes || [], root = nodes[packet?.rootIndex ?? 0];
  if (!root) return [];
  const name = node => node?.extraNodeData?.name ?? null;
  const follow = node => node?.redirectNode != null && node.children?.length === 0 ? nodes[node.redirectNode] : node;
  return (root.children || []).map(i => nodes[i]).filter(n => name(n)).map(node => {
    const words = new Set(), shapes = [];
    const walk = (at, shape, depth) => {
      const children = (follow(at)?.children || []).map(i => nodes[i]).filter(n => name(n));
      if (!children.length || depth === 4) { if (shape.length && shapes.length < 24) shapes.push(shape.join(' ')); return; }
      for (const child of children.slice(0, 40)) {
        const literal = child.flags?.command_node_type === 1;
        if (literal) words.add(name(child));
        walk(child, [...shape, literal ? name(child) : `<${name(child)}>`], depth + 1);
      }
    };
    walk(node, [], 0);
    return {name: name(node), words: [...words].slice(0, 100), shapes};
  }).slice(0, 5000);
}
