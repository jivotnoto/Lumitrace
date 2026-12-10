# Lumitrace mobile APKs for private testing

These are existing debug-signed APKs mirrored byte for byte from the
Gitea project. They are not new Community Edition builds or public releases.
The [source-only review](https://github.com/jivotnoto/volmon/tree/review/public-source)
remains separate.

| Device | APK | Minimum Android API | Version code |
|---|---|---:|---:|
| Phone | [Android 0.1.3](volmon-android-debug-0.1.3.apk) | 29 | 4 |
| Watch | [Wear OS 0.2.2](volmon-wear-0.2.2.apk) | 30 | 4 |

SHA-256:

```text
eef56e6ce26b81c8a287aac39ba0057e5d1cd68f0c0557a51a0ddd5ee8ceb67b  volmon-android-debug-0.1.3.apk
c8019a889d62d02364811dec565fe0ff57c882d8f349dffdd425a1a27e8ba36b  volmon-wear-0.2.2.apk
```

Both APK signatures verified. In-place updates require the same signing
identity as the installed app. Do not uninstall just to bypass a signing
mismatch: uninstalling clears app data. See the [mobile instructions](https://github.com/jivotnoto/volmon/blob/review/public-source/android-app/README.md)
for Wear OS installation.
