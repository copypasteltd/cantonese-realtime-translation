plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "local.cantonese.caption"
    compileSdk = 35
    defaultConfig { applicationId = "local.cantonese.caption"; minSdk = 26; targetSdk = 35; versionCode = 1; versionName = "0.1.0" }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
}
dependencies { implementation("com.squareup.okhttp3:okhttp:4.12.0") }
