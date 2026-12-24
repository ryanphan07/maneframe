1. Write `docs/releases/<version>.md`, date that version's heading in `CHANGELOG.md`, and merge both to main.
2. Wait for CI on main, close Maneframe and any llama-server, then `git switch main; git pull`.
3. Run `powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version <version>` (add `-DryRun` to publish nothing).
4. It checks, builds and tests the zip, then asks `Publish this? [y/N]`. Only `y` publishes.
5. If it stops, fix what it says and run the same command again.
