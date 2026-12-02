plugins { id("com.android.application") version "8.9.1" }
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
