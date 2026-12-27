# Contributing

- **Bugs and ideas:** [open an issue](https://github.com/ExtraLytro/ExtraLytro/issues). Remove
  your camera's serial number, its Wi-Fi name and your user name from any log first. Problems
  with the desktop app go to [ExtraStudio](https://github.com/ExtraLytro/ExtraStudio/issues).
- **Security problems:** see [SECURITY.md](SECURITY.md), not a public issue.
- **Code and findings:** open a pull request against `master`.
  [docs/DEVELOPING.md](docs/DEVELOPING.md) covers the setup, code layout and tests.

## What a pull request needs

- **Tests.** New features and bug fixes come with automated tests in `tests/`. They use a
  fake camera, so you don't need a real one.
- **Evidence.** For a finding, say how you know: seen on a real camera (which firmware), read
  from the firmware, or a guess.
- **Honesty about hardware.** Code that hasn't run on a real camera belongs under
  "Experimental" in the README.
- **A warning where there's risk.** Research commands are welcome. Say what could go wrong,
  and keep the ones that can damage a camera behind `allow_dangerous`.
- **Nothing that isn't ours to share.** No stock firmware, camera backups or calibration files.
- **Compatible licences.** ExtraLytro is GPL-3.0-or-later, and so is what you contribute.
