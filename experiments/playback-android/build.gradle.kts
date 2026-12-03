plugins {
    id("com.android.application") version "8.10.1"
    id("org.jetbrains.kotlin.android") version "2.2.20" apply false
}
android {
    namespace = "example.radioprobe"
    compileSdk = 35
    defaultConfig {
        applicationId = "example.radioprobe.phasedffmpeg"
        minSdk = 24
        targetSdk = 35
        ndk.abiFilters += "arm64-v8a"
    }
    buildTypes { release { signingConfig = signingConfigs.getByName("debug") } }
}
