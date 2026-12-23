allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

val newBuildDir: Directory =
    rootProject.layout.buildDirectory
        .dir("../../build")
        .get()
rootProject.layout.buildDirectory.value(newBuildDir)

subprojects {
    val newSubprojectBuildDir: Directory = newBuildDir.dir(project.name)
    project.layout.buildDirectory.value(newSubprojectBuildDir)
}
subprojects {
    project.evaluationDependsOn(":app")
}

// A release build ran AGP's lintVital (about 15 s of it on a busy PC, never cached) and held a build slot for
// over 60 s. No check reads its result: `flutter analyze` and `flutter test` cover the app.
subprojects {
    tasks.configureEach {
        if (name.startsWith("lintVital") || (name.startsWith("generate") && name.contains("LintVital"))) enabled = false
    }
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}
