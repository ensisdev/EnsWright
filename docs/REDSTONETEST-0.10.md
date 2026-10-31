# RedstoneTest 0.10

RedstoneTest is an agent-facing Python test framework over EnsLab. It reuses
MockBukkit for mock execution; it is not a new universal Bukkit emulator.
Existing enslab imports, CLI, DeepTest and MCP remain compatible.

Install: `python -m pip install -e '.[test]'`.

```python
from redstonetest import Sandbox, Scenario
with Sandbox('dist/EnsLab-MockRuntime.jar',
             ['dist/RedstoneReference.jar'], java='/jdk21/bin/java') as box:
    box.player('Alex')
    test = (Scenario('permission')
        .call('player.command', player='Alex', command='rtref restricted')
        .call('player.messages', player='Alex', save='messages')
        .contains('$messages', 'denied'))
    assert box.run(test)['passed']
```

Use Suite.add / Suite.matrix / Suite.run for parallel cross-target scenarios.
Suite.repeat(cycles=3) uses separate cycle roots and records cycles.json.
PluginTestCase supports unittest projects. Pytest integration is opt-in:
`pytest -p redstonetest.pytest_plugin --rt-runtime dist/EnsLab-MockRuntime.jar
--rt-plugin dist/RedstoneReference.jar --rt-java /jdk21/bin/java`.
The `redstone` fixture yields the owned Sandbox, automatically closed per test.
The redstonetest CLI and `python -m redstonetest` accept the existing EnsLab CLI.

## Reference plugin

`reference-plugin` contains the source. `RedstoneReference.jar` is the normal
fixture; `RedstoneReference-Faulty.jar` intentionally charges twice.
Commands: /rtref menu, reset, balance, restricted, save, load, task, world, hud,
work. Config fault switches: double-charge, slow-work, retain-player.
The plugin is for isolated development worlds, not production deployment.

Rebuild: `python scripts/build_reference.py` (JDK compiler required).
Repeat actual acceptance: `python scripts/validate_reference.py`.
The supplied script selects .enslab-downloads/jdk-21.0.2/bin/java; pass `--java /your/jdk21/bin/java --cycles 3` for your local installation. Mock runtime remains pinned to Paper API 1.21.4.

## Coverage boundaries

New acceptance covers three clean runs and three fault runs, eight checks each:
menu, exact charge, close, permission denial, persistence, delayed scheduler,
TAB command and workload command. This is 48 checks, not all Minecraft APIs.
World mutation exists in the fixture but is not certified by this acceptance.
Folia ownership RPC, newer graphical clients and Docker retain prior limits.
A single Bukkit plugin cannot itself certify proxy protocols, JFR parsers,
heap parsers, remote workers or all server families. Those remain separate
DeepTest/workbench/profiler tests. The existing unit suite is run separately.
Historical verification files lost in the previous truncated ZIP are documented
in ZIP-ONARIM-NOTU.md. They are not recreated as fabricated acceptance evidence.

## Release validation

The final regression log is verification/v0.10/regression.txt. Pytest integration
acceptance is verification/v0.10/pytest.txt; six actual mock reference sessions
are recorded in verification/v0.10/reference.json.
The repeat runner now assigns a fresh invocation directory on every call, so a
previous completed DeepTest queue cannot silently replace a new test cycle.
