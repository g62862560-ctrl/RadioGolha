plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val productionMain = rootProject.file("../../android/app/src/main")
val sharedSources = layout.buildDirectory.dir("generated/shared-sources")
val sharedAssets = layout.buildDirectory.dir("generated/shared-assets")
// Use a root holding both ABI folders for a dual-ABI package, or only the desired ABI folder for a standalone APK.
val ffmpegJniLibsDir = providers.gradleProperty("ffmpegJniLibsDir")

android {
    namespace = "com.radiogolha"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.radiogolha.ffmpeg"
        minSdk = 24
        // Match the production comparison build; this experiment is not a Play submission.
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
        ndk.abiFilters += listOf("arm64-v8a", "x86_64")
    }

    buildTypes {
        // Debug uses the standard debug key; no release signing credentials are configured.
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

    sourceSets["main"].apply {
        res.srcDir(productionMain.resolve("res"))
        assets.srcDir(sharedAssets)
        if (ffmpegJniLibsDir.isPresent) {
            jniLibs.srcDir(rootProject.file(ffmpegJniLibsDir.get()).also { dir ->
                require(listOf("arm64-v8a", "x86_64").any { dir.resolve("$it/libnative_decoder.so").isFile }) {
                    "ffmpegJniLibsDir must contain arm64-v8a/libnative_decoder.so or x86_64/libnative_decoder.so: $dir"
                }
            })
        }
    }

    // Keep JNI libraries uncompressed for Android's 16 KB APK alignment.
    packaging.jniLibs.apply {
        useLegacyPackaging = false
        excludes += setOf("**/libffmpegprobe.so", "**/libvlc*.so")
    }
}

kotlin.compilerOptions.jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)

val syncSharedSources by tasks.registering(Sync::class) {
    from(productionMain.resolve("java")) {
        include("com/radiogolha/MainActivity.kt", "com/radiogolha/StationStore.kt")
    }
    into(sharedSources)
}
kotlin.sourceSets.named("main") { kotlin.srcDir(syncSharedSources) }

val syncSharedTests by tasks.registering(Sync::class) {
    from(productionMain.resolve("../test/java")) {
        include("com/radiogolha/StationStoreTest.kt")
    }
    into(layout.buildDirectory.dir("generated/shared-tests"))
}
kotlin.sourceSets.named("test") { kotlin.srcDir(syncSharedTests) }

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}

val syncSharedAssets by tasks.registering(Sync::class) {
    from(rootProject.file("../../src/RadioGolha/radios.json"))
    into(sharedAssets)
}
tasks.named("preBuild") { dependsOn(syncSharedAssets) }
