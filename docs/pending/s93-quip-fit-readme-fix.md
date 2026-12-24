# s93: the only spoken line finishes with the video (branch s93-quip-fit-readme-fix)

## Decisions (no number yet)
- **A video's only spoken line moves as far earlier as it needs to finish before the end** (not before 0), however far that is. This replaces D44's smaller call "also moves `MAX_SHIFT_SEC` earlier". Alternative considered: keep the `MAX_SHIFT_SEC` limit and let the end be cut off. Why: a cut-off line is worse than an early one, and dropping it leaves the video silent. Tradeoff: the line can be spoken well before the moment it describes.
- "Only spoken line" for this rule means only one quip has audio at all (the brief's `len(audio_quips) == 1`). With two or more spoken lines of which none fits, the kept one still moves `MAX_SHIFT_SEC`, as before (multi-line logic was out of scope).
- The start is rounded down to 2 decimals, so rounding cannot push the end past the video.
- Two existing assertions expected the old limit and were changed: `test_audio.py` (7.0 to 6.0) and `test_progressive.py` (6.0 to 5.0).

## For STATE
- A line longer than the whole video still starts at 0 and is cut off.
- A partial result does not show the only line until the last window is done (unchanged).

## For CONVENTIONS
- Test counts on this branch: 986 backend passed (with ffmpeg and ffprobe on PATH), 52 frontend passed; Commands still says 982.
- Timing: "moves earlier by at most `MAX_SHIFT_SEC`" now has an exception for a video's only spoken line.

## For README
- "To switch models later, double-click `Change model.bat`" should say to close Maneframe first, as `packaging/Read me first.txt` now does.

## For CHANGELOG
- When a video has one spoken line and it would run past the end, it now starts early enough to finish.
- The package's read-me says to close Maneframe before running `Change model.bat`.

## Hand check
- Not done: no real clip was run and the package was not built. Covered by unit tests only.
