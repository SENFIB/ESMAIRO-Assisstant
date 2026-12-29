plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

val pythonOutput = layout.buildDirectory.dir("generated/esmairo-python")
val copyEsmairoPython by tasks.registering(Copy::class) {
    // Copy only the shared package, not tests, platform projects, or credentials.
    from("../../esmairo_core") {
        include("*.py", "Vosk-Persian-Model-LICENSE.txt")
        into("esmairo_core")
    }
    into(pythonOutput)
}
val copyEsmairoLicenses by tasks.registering(Copy::class) {
    from("../../licenses") { include("*.txt") }
    into(layout.buildDirectory.dir("generated/esmairo-assets/licenses"))
}

android {
    namespace = "com.esmairo.assistant"
    compileSdk {
        version = release(37) {
            minorApiLevel = 0
        }
    }

    defaultConfig {
        applicationId = "com.esmairo.assistant"
        minSdk = 24
        targetSdk = 37
        versionCode = 1
        versionName = "0.1.0"
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            // SciPy is intentionally omitted: esmairo_core has tested NumPy
            // fallbacks for the small set of operations used by the core.
            install("numpy==1.26.2")
            install("pycryptodome==3.21.0")
            install("jdatetime==5.2.0")
            install("hijridate==2.6.0")
        }
    }
}
// Chaquopy accepts a Provider and carries the copy task dependency into its
// source tasks.  AGP 9 rejects Provider instances in Android SourceSet dirs,
// so use a concrete path there and declare the asset merge dependencies.
chaquopy.sourceSets.getByName("main").srcDir(pythonOutput)
android.sourceSets.getByName("main").assets.srcDir(
    layout.buildDirectory.dir("generated/esmairo-assets").get().asFile
)
tasks.configureEach {
    if (name.startsWith("merge") && name.endsWith("PythonSources")) {
        dependsOn(copyEsmairoPython)
    }
    if (name.startsWith("merge") && name.endsWith("Assets")) {
        dependsOn(copyEsmairoLicenses)
    }
}
tasks.named("preBuild") { dependsOn(copyEsmairoPython, copyEsmairoLicenses) }

dependencies {
    implementation("com.alphacephei:vosk-android:0.3.75@aar")
    implementation("net.java.dev.jna:jna:5.18.1@aar")
}
