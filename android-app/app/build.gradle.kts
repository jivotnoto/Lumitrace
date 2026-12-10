plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "io.axpert.platform"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.axpert.platform"
        minSdk = 29
        targetSdk = 35
        versionCode = 4
        versionName = "0.1.3"
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.webkit:webkit:1.12.1")
}

val debugApkFile = layout.buildDirectory.file("outputs/apk/debug/app-debug.apk")
val exportedDebugApkName = "volmon-android-debug-${android.defaultConfig.versionName}.apk"
val exportedDebugApkFile = rootProject.layout.projectDirectory.dir("..").file(exportedDebugApkName)
val copyDebugApkToRepoRoot by tasks.registering {
    description = "Copies the debug APK to the repository root for easy manual installation."
    group = "build"
    inputs.file(debugApkFile)
    outputs.file(exportedDebugApkFile)
    doLast {
        copy {
            from(debugApkFile)
            into(rootProject.layout.projectDirectory.dir(".."))
            rename { exportedDebugApkName }
        }
    }
}

tasks.matching { it.name == "assembleDebug" }.configureEach {
    finalizedBy(copyDebugApkToRepoRoot)
}
