# Android @JavascriptInterface access is annotated and kept by the Android toolchain.
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}
