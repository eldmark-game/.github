# .github

The public face of the [eldmark-game](https://github.com/eldmark-game) organization.

- `profile/README.md` is what visitors see on the organization's page.
- `img/` holds the cards it shows. They are SVG files drawn by `draw.py`, not edited by hand.
- `draw.py` reads the numbers from the GitHub API and from the README, roadmap and devlog feed of
  [Eldmark](https://github.com/eldmark-game/Eldmark), and redraws every card.
- `.github/workflows/redraw.yml` runs it every night and on every change to `draw.py`.
- `assets/avatar.png` is the organization avatar (the crown of the favicon at 512 px). GitHub has no
  API to upload it: set it by hand in the organization settings.

Run it locally with `python draw.py` (needs `fonttools` and `brotli`, and a `GITHUB_TOKEN` / `GH_TOKEN`
or a logged-in `gh` CLI).
