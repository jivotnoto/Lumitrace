# Keep Activity/Fragment subclasses
-keep public class * extends android.app.Activity
-keep public class * extends androidx.fragment.app.FragmentActivity

# Prevent stripping JSON field access used via reflection
-keepclassmembers class org.json.** { *; }
