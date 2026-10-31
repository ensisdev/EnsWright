// Before 1.13 the channel registration message was the bare name REGISTER; namespaced identifiers came with 1.13.
export function registerChannelName(version) {
  const match = /^1\.(\d+)/.exec(String(version));
  return match && Number(match[1]) < 13 ? 'REGISTER' : 'minecraft:register';
}
