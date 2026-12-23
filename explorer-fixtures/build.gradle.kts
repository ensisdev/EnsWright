// One JAR per laboratory plugin: deliberate faults and harmless look-alikes for the explorer.
repositories { mavenCentral(); maven("https://repo.papermc.io/repository/maven-public/") }
dependencies { "compileOnly"("io.papermc.paper:paper-api:1.21.4-R0.1-SNAPSHOT") }

val fixtures = mapOf(
    "BrokenAltar" to listOf("altar"), "RefundTrade" to listOf("starter", "trade"), "OpenBank" to listOf("wire"),
    "LeakyMenu" to listOf("profile"), "HeavyScan" to listOf("scan"),
    "MobInvasion" to listOf("invasion"), "FairMarket" to listOf("market", "send", "bonus"),
)
val fixtureJars = tasks.register("fixtureJars")
for ((name, commands) in fixtures) {
    val text = layout.buildDirectory.dir("descriptors/$name")
    val describe = tasks.register("describe$name") {
        outputs.dir(text)
        inputs.property("commands", commands)
        doLast {
            text.get().file("plugin.yml").asFile.writeText("name: $name\nversion: '1.0'\nmain: dev.ensisdev.enswright.explorerfixtures.$name\n" +
                "api-version: '1.21'\ncommands:\n" + commands.joinToString("") { "  $it:\n    description: Laboratory command\n" })
            text.get().file("config.yml").asFile.writeText(if (name == "BrokenAltar") "altar:\n  world: world\n  x: 1450\n  y: 70\n  z: -820\n" else "enabled: true\n")
        }
    }
    val jar = tasks.register<Jar>("jar$name") {
        dependsOn("classes", describe)
        archiveFileName.set("$name.jar")
        destinationDirectory.set(layout.buildDirectory.dir("fixtures"))
        from(text)
        from(project.the<SourceSetContainer>()["main"].output) {
            include("net/milkbowl/**", "dev/ensisdev/enswright/explorerfixtures/Fixture*.class", "dev/ensisdev/enswright/explorerfixtures/$name*.class")
        }
    }
    fixtureJars.configure { dependsOn(jar) }
}
