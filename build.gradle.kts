plugins { kotlin("jvm") version "2.1.20" apply false }

allprojects {
    group = "dev.ensisdev.enswright"
    version = "0.2.0"
    repositories { mavenCentral(); maven("https://repo.papermc.io/repository/maven-public/") }
}
subprojects {
    if (name != "client-bridge") {
        apply(plugin = "java")
        configure<JavaPluginExtension> { toolchain.languageVersion.set(JavaLanguageVersion.of(21)) }
        tasks.withType<JavaCompile>().configureEach { options.encoding = "UTF-8" }
    }
}
