# Going public: checklist

Nothing here has been published. The first alpha is **source only**: people who just
want their photos use [ExtraStudio](https://github.com/ExtraLytro/ExtraStudio).

1. **Merge** the release branch into `master` with the tests green.
2. **Deal with the git history.** The current files no longer name the test camera's
   serial number or Wi-Fi name, but older commits do (one in its message), and the
   camera's unlock is derived from the serial. Some commits also carry a personal email
   address. Publish from a **fresh repository** with one starting commit and keep this
   one private as the archive. Rewriting the history in place is riskier: GitHub can
   keep old commits reachable.
3. **Check the files once more** for private details: serial numbers, Wi-Fi names, email
   addresses. The stock firmware, `captures/`, `backups/` and `vendor/` must not be in git.
4. **Sibling repos:** the README links to ExtraStudio and ExtraCompanion. Make them
   public too, or remove the links.
5. **Hardware check (optional for an alpha):** `scripts/hwcheck.py` over Wi-Fi. Move
   whatever passes out of the README's experimental list.
6. **Tag** `v0.1.0-alpha.1`, make the repository public, and publish a pre-release from
   the tag.
