plugins { kotlin("jvm") }
kotlin { jvmToolchain(21) }
dependencies { compileOnly("io.papermc.paper:paper-api:1.21.4-R0.1-SNAPSHOT") }
tasks.jar {
    archiveFileName.set("EnsWright-Fixture.jar")
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
    from(configurations.runtimeClasspath.get().map { if (it.isDirectory) it else zipTree(it) })
}
