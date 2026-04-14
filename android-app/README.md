# Android App Shell

This Android project targets Android 10+ (`minSdk 29`) and uses a Kotlin `WebView` shell around the shared local web UI.

## Planned Native Additions

- saved local server profiles
- certificate onboarding and trust UX
- secure session persistence
- optional app lock before privileged actions

## Current Behavior

- loads a configured local HTTPS endpoint
- supports modern Android versions
- warns when the backend presents a self-signed or private CA certificate
