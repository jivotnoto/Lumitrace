# Reporting and operating safely

Report security issues privately through GitHub's **Report a vulnerability**
when enabled, or contact the maintainer privately. If no private channel is
available, request one without posting details. Never attach backups, .env,
tokens, private keys, installation addresses or identifiable telemetry.

Deploy only on a trusted, isolated LAN. The backend has privileged host,
device and Docker socket access, including for restores. Treat administrators
and installed code as trusted host operators. Do not expose the stack directly
to the Internet. Use HTTPS, limit network access to broker and monitoring
ports, and change bootstrap credentials. Guest monitoring is enabled by
default. Disabling app guest reads does not secure anonymous Grafana or
Prometheus access. Backups and emergency snapshots are sensitive.
Verify manufacturer limits before authorizing writes. Software does not
replace equipment protection.
