# Going public: checklist

Nothing here has been published. The first alpha is **source only**: people who just
want their photos use [ExtraStudio](https://github.com/ExtraLytro/ExtraStudio).

1. **Merge** the release branch into `master` with the tests green.
2. **Check for private details** (serial numbers, Wi-Fi names, personal email addresses)
   in the files, commits and pull requests. GitHub keeps pull request commits even after
   a history rewrite. The stock firmware, `captures/`, `backups/` and `vendor/` must not
   be in git.
3. **Sibling repos:** the README links to ExtraStudio. Make it public too, or remove the
   link. ExtraCompanion isn't public yet, so don't link to it.
4. **Hardware check (optional for an alpha):** `scripts/hwcheck.py` over Wi-Fi. Move
   whatever passes out of the README's experimental list.
5. **Tag** `v0.1.0-alpha.1`, make the repository public, and publish a pre-release from
   the tag.

Releases are immutable: once one is published, its files and tag can't be changed. Check the
draft before publishing; to fix a published release, make a new version.
