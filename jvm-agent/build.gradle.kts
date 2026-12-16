plugins { java }
dependencies { implementation("net.bytebuddy:byte-buddy:1.17.2"); implementation("com.google.code.gson:gson:2.11.0") }
tasks.jar {
    archiveFileName.set("EnsWright-Agent.jar")
    manifest { attributes["Premain-Class"] = "dev.ensisdev.enswright.agent.EnsAgent" }
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
    from(configurations.runtimeClasspath.get().map { if (it.isDirectory) it else zipTree(it) })
    exclude("META-INF/*.SF", "META-INF/*.RSA", "META-INF/*.DSA", "module-info.class")
}
// The profiler agent also runs in Java 17 fixtures; game runtimes still require 21.
tasks.withType<JavaCompile>().configureEach { options.release.set(17) }

val bootstrapJar by tasks.registering(Jar::class) {
    dependsOn(tasks.compileJava)
    archiveFileName.set("enswright-bootstrap.jar")
    destinationDirectory.set(layout.buildDirectory.dir("bootstrap"))
    from(sourceSets.main.get().output) { include("dev/ensisdev/enswright/agent/HookRuntime*.class") }
}
tasks.jar {
    dependsOn(bootstrapJar)
    exclude("dev/ensisdev/enswright/agent/HookRuntime*.class")
    from(bootstrapJar.flatMap { it.archiveFile }) { into("META-INF") }
}
