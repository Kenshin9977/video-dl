import com.android.build.gradle.LibraryExtension

// Same shape as serious_python_android, the plugin every flet app already builds,
// so this compiles with whatever Gradle and Android Gradle Plugin flet's template uses.
buildscript {
    repositories {
        google()
        mavenCentral()
    }
    dependencies {
        classpath("com.android.tools.build:gradle:8.13.2")
    }
}

group = "com.videodl.share_target"
version = "0.1.0"

rootProject.allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

apply(plugin = "com.android.library")

configure<LibraryExtension> {
    namespace = "com.videodl.share_target"
    compileSdk = 36

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        minSdk = 21
    }
}
