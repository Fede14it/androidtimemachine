import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.ksp)
}

// Given by the release workflow, which counts the last number; android/version has the first two.
val release: List<Int>? = System.getenv("ATM_APP_VERSION")?.let { version ->
    version.split('.').map(String::toInt).also { numbers -> require(numbers.size == 3 && numbers.all { it in 0..999 }) { version } }
}

android {
    namespace = "org.androidtimemachine.companion"
    compileSdk = 36

    defaultConfig {
        applicationId = "org.androidtimemachine.companion"
        minSdk = 29
        targetSdk = 36
        versionCode = release?.let { (major, minor, build) -> major * 1_000_000 + minor * 1000 + build } ?: 1
        versionName = release?.joinToString(".") ?: "${rootDir.resolve("version").readText().trim()}-dev"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildTypes {
        // Read by SelfUpdate in the packages it is offered.
        debug {
            manifestPlaceholders["kind"] = "test"
        }
        release {
            manifestPlaceholders["kind"] = "published"
            // Signed afterwards by scripts/sign-app.sh: the key never enters the build.
            isMinifyEnabled = false
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    lint {
        // Distributed as an APK, not through the Play Store, whose policies these permissions break.
        disable += setOf("ScopedStorage", "QueryAllPackagesPermission", "BatteryLife")
        warningsAsErrors = false
        abortOnError = true
    }
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

ksp {
    arg("room.schemaLocation", "$projectDir/schemas")
}

// The unit tests run on a computer, where the same classes come with that computer's native library.
configurations.matching { it.name.endsWith("UnitTestRuntimeClasspath") }.configureEach { exclude(module = "conscrypt-android") }

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.work.runtime)
    implementation(libs.androidx.room.runtime)
    implementation(libs.androidx.room.ktx)
    ksp(libs.androidx.room.compiler)
    implementation(libs.androidx.documentfile)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.okhttp)
    implementation(libs.retrofit)
    implementation(libs.retrofit.serialization)
    implementation(libs.zxing.embedded)
    implementation(libs.conscrypt.android)

    testImplementation(libs.junit)
    testImplementation(libs.conscrypt.jvm)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.junit)
}
