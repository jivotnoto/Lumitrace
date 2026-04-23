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
- reloads the active server view after app background/foreground transitions to avoid stale display/data
- applies mobile-friendly WebView viewport + zoom settings for better readability
- keeps the top control bar compact so dashboard/statistics content is easier to view on smaller screens
- includes Overview, Compact, Solar, and Battery/Grid home screen widgets
- refreshes widgets from the saved server URL, including a manual refresh button and a best-effort 10-second background refresh while widgets are placed
- after changing the server IP/subnet, open Settings, enter the current URL, test the connection, and save so the widget does not keep using the old address
