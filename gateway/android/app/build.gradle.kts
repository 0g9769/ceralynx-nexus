plugins {
    id("com.android.application")
}

android {
    namespace = "com.ceralynx.kernel.nexus"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.ceralynx.kernel.nexus"
        minSdk = 26
        targetSdk = 36
        versionCode = 401
        versionName = "0.4.1-dev"
    }
    buildTypes {
        getByName("release") {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures { buildConfig = false }
    packaging { resources.excludes += setOf("META-INF/*.kotlin_module") }
}
