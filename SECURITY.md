# Security

## Reporting a vulnerability

Please don't open a public issue. Use
[Report a vulnerability](https://github.com/ExtraLytro/ExtraLytro/security/advisories/new),
which only the maintainers can see, or write to extralytro.pa1e6@passmail.com. Say what you
found, how to reproduce it and the version or commit. You'll get a first reply within 14 days,
and credit in the release notes if you'd like it.

For the desktop app, report it in
[ExtraStudio](https://github.com/ExtraLytro/ExtraStudio/security/advisories/new) instead.

## Supported versions

Only the latest code on `master` gets fixes.

## Good to know

- `extralytro/safety.py` catches mistakes; it isn't a sandbox. A Lua script or native module
  running on the camera can do anything, so that alone isn't a vulnerability. A command that
  can damage the camera and isn't on the list is still worth reporting.
- The camera is unlocked with a code made from its serial number (SHA-1). That's the camera's
  own scheme. Keep your serial number private.
- The camera can't be recovered from damaged firmware without JTAG.
