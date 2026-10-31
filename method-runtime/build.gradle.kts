plugins { java }
dependencies { implementation("com.google.code.gson:gson:2.11.0") }
tasks.jar {
    archiveFileName.set("EnsLab-MethodRuntime.jar")
    manifest { attributes["Main-Class"] = "dev.ensisdev.enslab.method.MethodMain" }
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
    from(configurations.runtimeClasspath.get().map { if (it.isDirectory) it else zipTree(it) })
    exclude("META-INF/*.SF", "META-INF/*.RSA", "META-INF/*.DSA", "module-info.class")
}
