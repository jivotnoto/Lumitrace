# Contributing

Use Issues to report bugs or suggest features. Describe the problem, who
it affects, and what outcome would help. The maintainer decides what to
implement based on availability and priorities; an issue is not a
commitment to implement or respond.

This repository does not accept external pull requests or direct pushes.
The [MIT license](LICENSE) still governs use, modification, and redistribution.

## Maintainer Development

Use a disposable checkout, Python 3.12 virtual environment and synthetic
fixtures only. Never test against a production data directory or connected
inverter. Install requirements.txt and pytest in the virtual environment,
then run `python -m pytest`. Frontend tests: `node --test tests/frontend/*.cjs`
(Node 22). See android-app/README.md for Android builds.

Before proposing a release check the source tree, authorship, links, license
inventory, mobile notices, upgrade and restore compatibility. Publish signed
artifacts through Releases, not the source tree. No signing material, private
notes, device dumps, manuals or firmware in contributions.
