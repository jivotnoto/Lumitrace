# Keep WebView JS interface methods (called by name from JavaScript)
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}

# Keep AppWidgetProvider subclasses (referenced from AndroidManifest)
-keep public class * extends android.appwidget.AppWidgetProvider

# Keep Activity/Fragment subclasses
-keep public class * extends android.app.Activity
-keep public class * extends androidx.fragment.app.FragmentActivity

# Prevent stripping JSON field access used via reflection
-keepclassmembers class org.json.** { *; }
