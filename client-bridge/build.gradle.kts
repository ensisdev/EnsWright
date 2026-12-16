plugins { id("fabric-loom") version "1.9.2" }
repositories { maven("https://maven.fabricmc.net/") }
dependencies {
    minecraft("com.mojang:minecraft:1.21.4")
    mappings("net.fabricmc:yarn:1.21.4+build.8:v2")
    modImplementation("net.fabricmc:fabric-loader:0.16.10")
    modImplementation("net.fabricmc.fabric-api:fabric-api:0.119.3+1.21.4")
}
java { toolchain.languageVersion.set(JavaLanguageVersion.of(21)) }
tasks.remapJar { archiveFileName.set("EnsWright-ClientBridge-1.21.4.jar") }
