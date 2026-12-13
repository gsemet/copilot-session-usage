# Contributing to copilot-session-usage

## Setup

```bash
# Clone the repository
git clone https://github.com/gsemet/copilot-session-usage
cd copilot-session-usage

# Install dependencies (uses uv)
just dev
```

## Development workflow

```bash
# Run tests
just test

# Run full validation
just preflight

# Build documentation
just docs

# Serve docs with auto-reload
just docs-serve
```

## Code style

- **Formatter**: ruff (line length 100)
- **Linter**: ruff, ty, mypy
- **Type checker**: mypy (strict)
- **Test runner**: pytest with pytest-cov

## Adding features

1. Add or update code in `src/copilot_session_usage/`
2. Add tests in `tests/`
3. Update documentation in `docs/source/`
4. Run `just preflight` to validate
5. Submit a pull request

## Release process

1. Open the **Release** workflow under the repository's Actions tab.
2. Run it from the default branch, choosing `auto` to derive the major, minor, or
	patch bump from conventional commits, or choose an explicit bump. The workflow
	rejects dispatches from other branches. Enable `force` to create a patch release
	when `auto` finds no eligible commit.
	If `auto` finds no eligible commit, you can either wait for a user-impacting
	feature or bug fix and start a new release, or enable **Force a patch release
	when auto finds no eligible commit** when triggering the **Release** Action.
3. The workflow uses Commitizen to calculate the next version, prepares a local
	`vX.Y.Z` tag on the immutable dispatched commit, generates notes with the
	`gh-release-notes` skill through `gh copilot`, writes the final Markdown to
	`release-notes.md`, validates that file, and pushes the tag only after note
	generation succeeds. An empty forced range receives a generic `## Maintenance`
	note without a Copilot request. Non-empty forced ranges are still analyzed:
	Commitizen eligibility does not determine user impact. Generation uses Copilot's
	JSONL output to select only the structured final-answer message, never progress
	prose, tool output, or telemetry. The Python wrapper validates and writes the
	file itself; model-side file editing is not required. The CLI must support
	final-answer phases and terminal result events. Generation retries up to three
	times with a five-minute timeout per request, but stops immediately if the
	Copilot account's quota is exhausted. Exhausted attempts block publication
	rather than inventing maintenance notes. The validator
	rejects empty sections, mixed Maintenance output, bare URLs, exact duplicate
	bullets, and commentary outside the release sections. It does not create a
	version/changelog commit.
4. The generated notes are uploaded as an artifact and used to create the GitHub
	Release. Enable the `draft` option if the release needs review before publishing.
5. The release workflow runs CI before creating the GitHub Release and, for a
	non-draft release, publishes the tagged package to PyPI via OIDC in the same
	workflow. Draft releases are not published to PyPI until the **Publish existing
	tag to PyPI** workflow is run manually.

Automatic generation requires a repository secret named `COPILOT_GITHUB_TOKEN`.
It must be a fine-grained token with the **Copilot Requests** permission. Reviewed
notes supplied manually do not require this secret. The normal Actions `GITHUB_TOKEN`
is used for repository writes and GitHub Release creation.

If Copilot is unavailable or its quota is exhausted, review and write the release
notes manually against the exact release range. Then pass the Markdown file to the
workflow; this skips Copilot but still validates the range and note format before
creating the tag or release:

```bash
gh workflow run release.yml --ref main -F release_notes=@release-notes.md
```

The format validator cannot verify that manually written notes accurately describe
the release or link to the right documentation; review those details before running
the workflow. The manual release-note recovery workflow also accepts
`-F release_notes=@release-notes.md` along with its required `tag` input.

The **Generate release notes (manual)** workflow remains available when notes need
to be regenerated for an existing tag without creating a new release. The
**Publish existing tag to PyPI** workflow accepts only a verified version tag from
the default branch and checks the built package version before publication.
