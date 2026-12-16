# Third-party components

EnsWright's own code is MIT. Dependencies retain their original licenses.
Embedded runtime JARs contain third-party bytecode; extracted legal notices
are retained in `third-party-notices/` where supplied by dependency archives.

Primary projects and corresponding upstream source:

- MockBukkit: https://github.com/MockBukkit/MockBukkit — MIT
- Paper / Paper API: https://github.com/PaperMC/Paper — see upstream licenses
- Kotlin: https://github.com/JetBrains/kotlin — Apache-2.0
- Gson: https://github.com/google/gson — Apache-2.0
- Byte Buddy: https://github.com/raphw/byte-buddy — Apache-2.0
- JMH: https://github.com/openjdk/jmh — GPL-2.0 with Classpath Exception
- Adventure: https://github.com/KyoriPowered/adventure — MIT
- Fabric API: https://github.com/FabricMC/fabric — Apache-2.0
- Fabric Loader: https://github.com/FabricMC/fabric-loader — Apache-2.0
- Yarn: https://github.com/FabricMC/yarn — CC0
- Tiny Remapper: https://github.com/FabricMC/tiny-remapper — LGPL-3.0
- Gradle Wrapper: https://github.com/gradle/gradle — Apache-2.0
- Mineflayer: https://github.com/PrismarineJS/mineflayer — MIT (optional npm runtime)

Minecraft software, assets, and native libraries are not included in the
release. Build tools fetch these separately from upstream as needed.
The Fabric client mod distribution contains only EnsWright classes and metadata.
Dependency coordinates and hashes for the included EnsWright builds are recorded
in `dist/SHA256.json` and the Gradle build scripts.

## 0.4 analysis references

No additional runtime Python dependency was introduced for bytecode, HPROF,
SQLite, TCP proxy, timeline or casebook support.

- JVM class format/instruction set: https://docs.oracle.com/javase/specs/jvms/se21/html/jvms-4.html
- HPROF tool context: https://docs.oracle.com/javase/8/docs/technotes/samples/hprof.html
- HotSpot diagnostic heap API: https://docs.oracle.com/en/java/javase/17/docs/api/jdk.management/com/sun/management/HotSpotDiagnosticMXBean.html
- SQLite Python backup API: https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup
- OCI engine integrations require a separately installed Docker or Podman and a caller-supplied image. No container/game image is distributed.

## 0.5 profiler references

No additional UI or Python runtime dependency: standalone HTML/CSS/JavaScript,
Python standard library, and a source-launched JDK JFR consumer.

- JFR streaming file consumer: https://docs.oracle.com/en/java/javase/17/docs/api/jdk.jfr/jdk/jfr/consumer/RecordingFile.html
- Recorded event model: https://docs.oracle.com/en/java/javase/17/docs/api/jdk.jfr/jdk/jfr/consumer/RecordedEvent.html
- JMH results originate from the existing separately licensed JMH runtime.

## 0.6 test-only dependencies and mapping references

The agent continues to use the bundled Byte Buddy and Gson versions. Its
bootstrap helper uses only JDK classes. Optional acceptance downloads H2 2.3.232
(MPL-2.0 / EPL-1.0), Caffeine 3.2.3 (Apache-2.0), and Playwright 1.56.1
(Apache-2.0). These dependencies/browsers are not included in release binaries.
Actual test artifact hashes are recorded under verification/v0.6/libraries.

- H2: https://github.com/h2database/h2database
- Caffeine: https://github.com/ben-manes/caffeine
- Playwright: https://github.com/microsoft/playwright
- Yarn 1.21.4 renderer mappings: https://maven.fabricmc.net/docs/yarn-1.21.4+build.8/net/minecraft/client/render/GameRenderer.html
- Folia ownership guidance: https://docs.papermc.io/paper/dev/folia-support/
