plugins { kotlin("jvm") }
kotlin { jvmToolchain(21) }
dependencies {
    compileOnly("io.papermc.paper:paper-api:1.21.4-R0.1-SNAPSHOT")
    implementation("com.google.code.gson:gson:2.11.0")
    testImplementation(kotlin("test"))
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.4")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}
tasks.test {
    useJUnitPlatform()
    // Windows JDK @argfile launcher reads paths with ACP, which corrupts non-ASCII workspace paths in test class dirs.
    val tmpClasses = file("${System.getProperty("java.io.tmpdir")}/enswright-test/${project.name}")
    doFirst {
        tmpClasses.deleteRecursively()
        tmpClasses.mkdirs()
        listOf("build/classes/kotlin/main", "build/classes/kotlin/test", "build/resources/main", "build/resources/test").forEach { rel ->
            val src = project.file(rel)
            if (src.exists()) src.copyRecursively(tmpClasses, overwrite = true)
        }
    }
    testClassesDirs = files(tmpClasses)
    classpath = files(tmpClasses) + files(configurations.testRuntimeClasspath.get().files.filter { it.isFile })
}
