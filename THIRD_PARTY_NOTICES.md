# Third-party notices

## Derived code

Home Assistant Axpert Inverter, Copyright (c) 2025 ArnyminerZ, MIT.
https://github.com/ArnyminerZ/ha-axpert-inverter
The complete original permission and warranty notice is retained in LICENSE.
Retain it with distributions. MIT covers Lumitrace code, not third-party
services, firmware, manuals, trademarks or separately licensed software.

## Forecast data

Weather data by [Open-Meteo](https://open-meteo.com/) under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Location data
via Open-Meteo from [GeoNames](https://www.geonames.org/). Lumitrace
summarizes forecast values and derives its own charging recommendation.
The free API is for non-commercial use only. Review
https://open-meteo.com/en/terms for hosted API usage limits and commercial use.
Alternative weather service: https://wttr.in/ by Igor Chubin and contributors;
server code at https://github.com/chubin/wttr.in (Apache-2.0). Service terms
are separate from code licensing.

## Separately installed components

- Grafana OSS (AGPL-3.0): https://grafana.com/licensing/
- Prometheus (Apache-2.0): https://github.com/prometheus/prometheus
- Eclipse Mosquitto (EPL or EDL): https://mosquitto.org/
- Home Assistant (Apache-2.0): https://github.com/home-assistant/core

Compose references separate images. Their contents and system libraries
remain under their respective licenses. This source release is not a
redistribution of those images.

## Build and runtime dependencies

Statistics and Battery History request Chart.js 4.4.7 from jsDelivr.
[Chart.js](https://github.com/chartjs/Chart.js/blob/v4.4.7/LICENSE.md)
is MIT licensed, Copyright (c) 2014-2024 Chart.js Contributors.
The library is not bundled in this source tree.

Python packages are installed from requirements.txt. Direct dependencies
include FastAPI (MIT), Uvicorn and HTTPX (BSD), python-multipart
(Apache-2.0), Paho MQTT (EPL-2.0 or BSD-3-Clause), PyUSB (BSD), Bleak (MIT),
prometheus-client (Apache-2.0 and BSD-2-Clause), cryptography (Apache-2.0 or BSD), pymodbus
(BSD) and pySerial (BSD). Optional extras bring additional packages.

The Android build uses Kotlin, AndroidX, Material Components, Google Play
services Wearable and the Android SDK. Google SDKs and services have
separate terms. See https://developers.google.com/android/guides/opensource.
The bundled Gradle wrapper is from Gradle (Apache-2.0);
see https://github.com/gradle/gradle and META-INF/LICENSE inside
android-app/gradle/wrapper/gradle-wrapper.jar. The distribution is
downloaded separately. JUnit and org.json are test dependencies only.

This is a source inventory, not an exhaustive notice bundle for compiled
APKs or container images. Resolve the exact versions, include transitive
notices and required license texts, and check redistribution terms before
publishing binaries.
