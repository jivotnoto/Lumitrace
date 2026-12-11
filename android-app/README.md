# Android App Shell

## Wear OS

For manual Wi-Fi installation, see [PowerShell watch installation and update instructions](#install-or-update-the-watch-from-powershell). They cover first-time pairing, the separate connection port, in-place installation, signing errors and disabling debugging afterward.

### Wear 0.2.2 Certificate Enrollment

No manual fingerprint entry: enable private certificates, tap **Trust this server**, confirm **Trust**, then **Save**. The enrollment TLS connection sends no login credentials or HTTP request, validates hostname/expiry, and stores the leaf pin only after confirmation and Save. It does not independently verify server identity: enroll on a trusted network. Normal authenticated connections require the stored certificate; renewal or an unexpected change is blocked until explicit re-enrollment. Existing pins remain compatible. Turning the switch off uses normal system/user CA trust.

The **Allow self-signed / private CA certificate** switch uses system/user trust when off and the accepted server certificate when on. Existing configured pins remain enabled after upgrade; turning the switch off keeps the fingerprint stored but unused.

- Standalone Wear module requires API 30+. Scroll vertically or use the crown/bezel. Live readings refresh every 10 seconds while foregrounded; weather reads the backend's cached forecast every minute, without triggering additional provider requests.
- Watch Settings accepts HTTPS URL and local admin login. Password/session migrate to Android Keystore encryption. One-time password entry remains; phone-assisted pairing is not yet implemented.
- Start/Stop require admin login and a confirmation tap, with no repeated PIN. This dedicated API is available to authenticated admin clients, not cryptographically restricted to watches. Browser/phone existing controls retain PIN checks.
- Start applies saved night commands, bypassing weather. Stop applies battery-first output and solar-only charging, leaving the schedule unchanged. Partial failures identify failed commands; uncertain requests are never retried automatically. Inspect the execution log before retrying.
- Install your CA on the watch, or use Trust this server on a trusted network. Accepted certificates remain bound to the server origin; expired certificates and hostname mismatches are rejected. Renewed pinned certificates require explicit re-enrollment. No authenticated trust-all fallback exists.
- Build/test in a disposable workspace with `:wear:assembleDebug :wear:testDebugUnitTest :wear:lintDebug`. Retain its previous signing identity; never uninstall to work around a signer mismatch.

This Android project targets Android 10+ (`minSdk 29`) and uses a Kotlin `WebView` shell around the shared local web UI.

## Planned Native Additions

- optional app lock before privileged actions
- multi-profile server switching

## Current Behavior

- server URL appears above the buttons, with a dedicated Refresh action
- failed page loads show connection guidance and retry up to three times while foregrounded
- loads time out after 25 seconds; Refresh can recover a failed or stopped renderer without clearing the session
- requires HTTPS for saved server profiles and never silently accepts an invalid certificate
- trusts system and Android user-installed CAs; alternatively, Settings can pin one explicitly confirmed server certificate fingerprint to one server origin
- rejects certificate expiry and hostname errors even when a fingerprint is pinned
- encrypts saved passwords and widget session cookies with the Android Keystore, migrating legacy values only after encryption succeeds
- restricts automatic login and the Android notification bridge to the configured server origin
- reconnects monitoring after resume without reloading the page or discarding dirty forms
- loads a configured local HTTPS endpoint
- supports modern Android versions
- warns when the backend presents a self-signed or private CA certificate
- includes a dedicated server settings screen
- preserves session cookies in WebView until manually cleared
- preserves the current WebView page/history when rotating between portrait and landscape
- reconnects the active server after background/foreground transitions to avoid stale display/data
- applies mobile-friendly WebView viewport + zoom settings for better readability
- keeps the top control bar compact so dashboard/statistics content is easier to view on smaller screens
- includes Overview, Compact, Solar, and Battery/Grid home screen widgets
- refreshes widgets from the saved server URL, including a manual refresh button and a configurable best-effort 5/15/30/60-minute background interval
- after changing the server IP/subnet, open Settings, enter the current URL, test the connection, and save so the widget does not keep using the old address

## Updating The Android App

Update the backend/server first, then install the newer APK over the existing app. Installing over the existing app keeps saved Android app data such as the server URL, saved credentials, WebView cookies, and widget configuration.

Do not uninstall the app unless you intentionally want to clear Android-side settings. Uninstalling removes the saved server profile and local app session data.

To build a debug APK from source:

```bash
cd android-app
./gradlew :app:assembleDebug
```

The debug APK is created at:

```text
android-app/app/build/outputs/apk/debug/app-debug.apk
```

For convenience, every debug build also copies the APK to the repository root as:

```text
volmon-android-debug-<version>.apk
```

For Windows development machines, make sure Gradle uses a Java 17+ runtime, such as the Android Studio JBR, before building.

### Reproducible build steps

From the repository root, with Docker and the Android SDK terms accepted:

```bash
docker build -f android-app/Dockerfile.build -t lumitrace-android android-app
docker run --rm -v "$PWD:/work" lumitrace-android gradle --no-daemon \
  :app:testDebugUnitTest :wear:testDebugUnitTest :app:assembleDebug :wear:assembleDebug
```

With JDK 17 and Android SDK 35 installed, the same tasks work from
`android-app` with `./gradlew` instead of `gradle`. Debug builds are for
testing. Use the same signing identity for updates. APKs are not source
files; look for signed downloads in Releases once published.

Use the HTTPS hostname included in your certificate. If you pin a leaf
certificate, independently verify it before trusting it and repeat this
when the server certificate changes.

### Install Or Update The Watch From PowerShell

Use the **Wear APK**, not the phone APK. A local debug build produces
`wear-debug.apk`; collaborators can download `volmon-wear-0.2.2.apk` from the
[private mobile preview tag](https://github.com/jivotnoto/volmon/tree/mobile-preview-0.1.3-0.2.2).
Install Android SDK Platform-Tools first (included with Android Studio).
Keep the PC and watch on the same trusted Wi-Fi network.

On the watch, enable Developer options and **ADB debugging / Wireless debugging**. If Developer options is hidden, tap the software/build version repeatedly in Settings -> System -> About. Menu names vary by watch.

Open PowerShell in the APK folder:

```powershell
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
if (!(Test-Path $adb)) { throw 'Set $adb to your installed adb.exe path' }
$apk = (Resolve-Path -LiteralPath (Read-Host 'Wear APK path')).Path
```

For first-time pairing, open **Pair new device / Pair using pairing code** on the watch and keep that screen open. Enter its pairing address below; ADB then prompts for the displayed six-digit code. Do not publish or save the pairing code.

```powershell
$pairAddress = Read-Host 'Pairing IP:port shown on watch'
& $adb pair $pairAddress
if ($LASTEXITCODE -ne 0) { throw 'Pairing failed; check the current port and code' }
```

Return to the main **Wireless debugging** screen. Its connection port is usually DIFFERENT from the pairing port. Pairing is normally needed only once; for subsequent updates start here:

```powershell
$watch = Read-Host 'Connection IP:port from main Wireless debugging screen'
& $adb connect $watch
& $adb devices -l
# Check that $watch is listed as device and is your watch before continuing.
& $adb -s $watch install -r $apk
if ($LASTEXITCODE -ne 0) { throw 'Install failed; do not uninstall the existing app' }
& $adb -s $watch shell am start -n io.axpert.platform.wear/.WearMainActivity
```

`Success` confirms installation. `install -r` updates in place and preserves saved app data. Use an APK signed with the same key and a non-decreasing version code; if you see `INSTALL_FAILED_UPDATE_INCOMPATIBLE` or `VERSION_DOWNGRADE`, obtain the correctly signed/newer APK. **Do not uninstall or clear app data to work around this.**

If connection is refused or the watch is offline, reopen Wireless debugging and recheck its current IP/connection port; ports can change after toggling debugging or reconnecting Wi-Fi. Keep the watch awake. If authorization fails, pair again with a fresh pairing code. A successful pair does not mean the connection port is the pairing port.

For a private/self-signed server certificate, open Lumitrace Settings, enable private certificates, tap **Trust this server -> Trust -> Save** on your trusted network. No certificate-hash typing is required.

When finished, disconnect ADB and turn off wireless debugging on the watch:

```powershell
& $adb disconnect $watch
```
