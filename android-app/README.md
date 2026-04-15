# Android App Shell

This Android project targets Android 10+ (`minSdk 29`) and uses a Kotlin `WebView` shell around the shared local web UI.

## Planned Native Additions

- optional app lock before privileged actions
- multi-profile server switching

## Current Behavior

- loads a configured local HTTP/HTTPS endpoint
- supports modern Android versions
- warns when the backend presents a self-signed or private CA certificate
- includes a dedicated server settings screen
- preserves session cookies in WebView until manually cleared
