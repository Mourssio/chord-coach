# Chord Coach

Find the chords of a song, then play along. The app listens to your
microphone and tells you, live, whether you're playing the right chord, which
notes are missing and which are extra. It works for guitar and keyboard.

![Chord Coach showing the target chord, its fingering and the note dial](docs/screenshot.png)

## Run it

```powershell
pip install -r requirements.txt
python server.py
```

Open http://localhost:8765 in Chrome or Edge and allow the microphone.

Song lookup needs your own Anthropic API key. Copy `.env.example` to `.env`
and paste the key after the `=` sign. The server re-reads the file on every
lookup, so no restart is needed. `.env` is ignored by git and is never served
to the browser.

The server listens on your own machine only, and the lookup route answers
only the app's own page, so another website open in your browser cannot run
lookups on your key.

Without an API key everything still works except **Find**: paste chords
instead (any chord sheet, ChordPro, or just `G D Em C`).

## How to use

- **Guitar / Keyboard**: pick your instrument. Guitar shows fingering diagrams
  and handles capo; keyboard shows the keys to press and the real-pitch chords.
- **Find**: type a song and artist. Claude searches chord sites and returns the
  chords (no lyrics). It takes 20 to 60 seconds and costs a few cents per song.
  Found songs are saved in your browser, and searching one again opens the
  saved copy (use "Search the web again" for a fresh lookup). The server also
  keeps every result in `lookups.json` (ignored by git), so a repeat search
  is free and gives the same chords. Songs with no hand-written chord sheet fall back to
  Chordify's auto-detected chords and are marked low confidence.
- **Listen to mic**: play the highlighted chord. The dial lights up every note
  it hears; ringed notes belong to the chord. When you match, the chord turns
  green and, with Auto-advance on, it moves to the next one.
- **Hear it** (or Space): hear the chord. Arrow keys move between chords.
- **Free play**: no target. It just names whatever chord you play.
- **Demo**: the detector listens to the app's own instrument instead of the mic.
- **Mic sensitivity**: raise it if a quiet instrument isn't picked up; lower it
  in a noisy room.

## Files

- `index.html`: the whole app (chord detection, diagrams, songbook).
- `server.py`: serves the page and the `/api/find` lookup (Claude Opus 5.5 with
  web search).
- `.env.example`: template for the `.env` file that holds your API key.
- `lookups.json`: your saved lookups, created on the first search. Not in git.

## Licence

MIT. See [LICENSE](LICENSE).
