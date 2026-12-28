# Release verification

Use [Semantic Versioning](https://semver.org/). Start at 0.1.0 and stay on 0.x while public interfaces evolve. Document incompatible changes before publishing. The [MIT license](../LICENSE) covers the distribution.

| Identifier | Value |
| --- | --- |
| Repository | `bleschunov/threads-mcp` |
| Distribution | `bleschunov-threads-mcp` |
| Import | `threads_mcp` |
| Command | `threads-mcp` |

## Verify locally

Run [the automated checks](../CONTRIBUTING.md) first. Build in a fresh checkout or use an empty output directory. Install the resulting wheel into a fresh environment, then run the installed commands.

```sh
uv build --no-sources
uv venv .smoke
uv pip install --python .smoke/bin/python dist/*.whl
.smoke/bin/python -I -c "import threads_mcp, importlib.metadata as m; print(m.version('bleschunov-threads-mcp'))"
.smoke/bin/threads-mcp --help
.smoke/bin/threads-mcp auth --help
```

In PowerShell use `.smoke\Scripts\python.exe`, `.smoke\Scripts\threads-mcp.exe` and the actual wheel filename. Check [the release workflow](../.github/workflows/release.yml) for the archive, license, console entry point and tag checks. Validate workflow syntax with `actionlint`. These checks require no real account. Keep [live verification](../CONTRIBUTING.md#optional-live-verification) separate.

## Configure Trusted Publishing

Create the GitHub environment `pypi` with required reviewers where available. Restrict release tag creation to authorized maintainers. In [PyPI publisher management](https://pypi.org/manage/account/publishing/) create a pending GitHub publisher for the first release. For an existing project open its Publishing settings. Configure the exact distribution name, owner `bleschunov`, repository `threads-mcp`, filename `release.yml` and environment `pypi`. [Trusted Publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/) uses short-lived OIDC credentials. No PyPI password or API token is required.

## Publish intentionally

1. Update the project version, lockfile and [changelog](../CHANGELOG.md). Check the [CI matrix](../.github/workflows/ci.yml) on macOS, Windows and Linux for Python 3.12–3.14.
2. When ready to upload, publish a GitHub Release with the matching tag, initially `v0.1.0`. The [published event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#release) includes published prereleases. Ordinary pushes, draft creation, CI dispatch and pull requests cannot trigger this workflow.
3. The workflow reruns all checks. A failed check blocks the build. A mismatched tag, build failure or failed smoke test blocks publishing. Only the publish job receives OIDC permission. It downloads the verified artifacts without checking out or rebuilding the project.
4. Verify the new PyPI version with `uvx --from bleschunov-threads-mcp==0.1.0 threads-mcp --help`, substituting the released version. Inspect existing artifacts before retrying an interrupted release.
