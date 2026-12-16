plugins { kotlin("jvm") }
kotlin { jvmToolchain(21) }
dependencies {
    implementation(project(":bridge-core"))
    implementation("org.mockbukkit.mockbukkit:mockbukkit-v1.21:4.39.0")
    implementation("com.google.code.gson:gson:2.11.0")
}
tasks.jar {
    archiveFileName.set("EnsWright-MockRuntime.jar")
    manifest { attributes["Main-Class"] = "dev.ensisdev.enswright.MockMainKt" }
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
    from(configurations.runtimeClasspath.get().map { if (it.isDirectory) it else zipTree(it) })
    exclude("META-INF/*.SF", "META-INF/*.RSA", "META-INF/*.DSA", "module-info.class")
}
