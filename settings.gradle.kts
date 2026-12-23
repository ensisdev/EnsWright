pluginManagement { repositories { gradlePluginPortal(); mavenCentral(); maven("https://maven.fabricmc.net/") } }
rootProject.name = "EnsWright"
include("bridge-core", "mock-runtime", "paper-bridge", "fixture-plugin", "jvm-agent", "benchmark", "method-runtime", "explorer-fixtures")
if (providers.gradleProperty("withClient").orNull == "true") include("client-bridge")
