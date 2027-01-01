# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.2] - 2027-01-01

### Changed

- Publishing is now a version tag and nothing else. Pushing a tag like `v1.0.2` runs
  `.github/workflows/release.yml`, which checks the tag against the version in `pyproject.toml`,
  runs the test suite, builds the sdist and wheel, and uploads with PyPI trusted publishing over
  OIDC. No API token is stored in the repository or in its secrets. A push to main never
  publishes, and a tag that does not match the manifest fails the workflow instead of uploading
  something mislabelled.

### Fixed

- `pyproject.toml` still said 1.0.0 after 1.0.1 went to PyPI, so the manifest and the release
  disagreed. Both now read 1.0.2, and the release workflow fails on any future drift.

## [1.0.1] - 2027-01-01

### Changed

- The README that ships on PyPI opens with the problem and states the corpus and the audit time
  (518 requests, 95 evidence sources, 4,012 identity assertions, about 2 seconds on Python 3.10),
  and gives `pip install traceveil-audit` as the install line instead of the development install
  from a clone. No code changed.
