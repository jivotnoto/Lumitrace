# Lumitrace app gallery

These are captures of the Lumitrace web interface running with synthetic
demo telemetry, not readings from a real installation. The Android app
uses the same web interface; these captures show the desktop layout.

## Live dashboard

![Live dashboard with separate voltage, current and power cards for PV1 and PV2](dashboard.jpg)

Compare the two PV strings, see current AC load and grid voltage, and
check battery SOC and temperature. Daily totals show how much solar energy
was produced and how much electricity was imported by pricing period.
The night charging schedule is visible below the totals.

## Energy statistics

![Seven-day energy chart comparing solar production, load, grid imports, and battery charge and discharge](energy-statistics.jpg)

Compare production, consumption, grid imports, and battery movement in
kWh. The example uses daily grouping; the final point is a partial day.
The Statistics page can group energy by day, week, month, or year, or
filter to a custom date range.

## Battery history

![Battery day chart with a state-of-charge line, charge and discharge power, and a table of exact peak times](battery-history.jpg)

Drill into one day to see SOC alongside charge and discharge power.
Grouped readings preserve peaks. Set a minimum discharge power to
find the busiest intervals, then export readings as CSV if needed.

[Back to the project README](../../README.md)
