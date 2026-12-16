# enswright-bot-runtime

Local protocol-player (Mineflayer) bot adapter for [EnsWright](https://github.com/ensisdev/EnsWright) — *Playwright for Minecraft*.

EnsWright's Python CLI spawns this Node runtime over stdio (`@enswright` prefixed JSON-RPC lines) and drives real Minecraft protocol bots against a local lab server: create/disconnect bots, send commands/chat, read messages and inventory snapshots, click GUI slots, dig/place blocks, track entities and resource-pack offers.

## Install

```sh
npm install enswright-bot-runtime
```

Normally you don't install this directly — install EnsWright itself:

```sh
pip install enswright
enswright bot --help
```

EnsWright looks for the bot runtime next to its checkout (`bot-runtime/index.mjs`). When using the npm package standalone, run it directly:

```sh
npx enswright-bot-runtime
```

It speaks line-delimited JSON-RPC on stdin/stdout (`capabilities`, `bot.create`, `player.command`, `inventory.click`, …). Connections are restricted to loopback lab servers.

## Requirements

- Node.js >= 22

## License

MIT — see https://github.com/ensisdev/EnsWright/blob/main/LICENSE
