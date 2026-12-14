# Releasing

FUOPS uses semantic versions (`MAJOR.MINOR.PATCH`) and GitHub releases. The
Marketplace detects updates from published releases, not from tags alone.

## Version choice

- **Patch** (`0.1.0` → `0.1.1`): compatible bug fixes and documentation changes.
- **Minor** (`0.1.1` → `0.2.0`): compatible new features, options or languages.
- **Major** (`0.x` → `1.0.0`): breaking changes that need user action, such as a
  removed option, a renamed entity or action, or a store change without migration.

While the version is `0.x`, minor versions may still contain small breaking changes;
they are listed at the top of the release notes.

## Checklist

1. `main` is current and the **Validate** workflow passes.
2. Run `scripts/dev` and `scripts/dev hassfest` locally.
3. Update `version` in `custom_components/fuops/manifest.json` and in
   `pyproject.toml`, and move the `Unreleased` section of `CHANGELOG.md` to the new
   version. If the release needs a newer Home Assistant, raise `homeassistant` in
   `hacs.json`, `MIN_HA_VERSION` in `const.py` and the `pytest-homeassistant` pin in
   `requirements_test.txt` together.
4. If the plan store format changed, bump `STORAGE_VERSION` (or the minor version)
   and add a migration with a test. Then save a store written by the previous
   release as `tests/fixtures/store_v<version>.json` and load it in
   `tests/test_compat.py`, so saved plans keep working after updates.
5. Commit, for example `Release 0.2.0`, then tag and push:

   ```bash
   git tag -a v0.2.0 -m "v0.2.0"
   git push origin main v0.2.0
   ```

6. Publish the release with notes (anything users must do first goes at the top):

   ```bash
   gh release create v0.2.0 --title "v0.2.0" --notes-file notes.md
   ```

   The **Release check** workflow fails if the tag does not match the manifest.
   Mark test builds as pre-releases; only users who turn on **Pre-release** get them.

## What users see

The release notes appear in the update entity under **Settings** → **Updates**.
Repositories added from a link are checked through the GitHub API every 48 hours;
repositories in the catalog every 6 hours. Keep old releases and tags: users can
choose **Install another version**.
