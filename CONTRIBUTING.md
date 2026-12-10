# Contributing

Use a feature branch, explain the behaviour change and add a regression
test. Include origins and license terms for third-party contributions.
Contributions to Lumitrace are under the project's MIT license.

Use a disposable checkout, Python 3.12 virtual environment and synthetic
fixtures only. Never test against a production data directory or connected
inverter. Install requirements.txt and pytest in the virtual environment,
then run `python -m pytest`. Frontend tests: `node --test tests/frontend/*.cjs`
(Node 22). See android-app/README.md for Android builds.

Before proposing a release check the source tree, authorship, links, license
inventory, mobile notices, upgrade and restore compatibility. Publish signed
artifacts through Releases, not the source tree. No signing material, private
notes, device dumps, manuals or firmware in contributions.
