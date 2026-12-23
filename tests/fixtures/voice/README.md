# Voice fixtures

All files are 16 kHz, mono, 16-bit WAV. No human voice is stored here.

- `silence.wav`, `tone.wav` (440 Hz, half a second), `noise.wav` (seeded random noise),
  `markers.wav`: made by `make_fixtures.py` (standard library only, fixed seed).
  In `markers.wav` each 20 ms frame is filled with its own 1-based index, so a test can tell
  which frames reached the recogniser.
- `phrase.wav`: made once with
  `say -o phrase.wav --data-format=LEI16@16000 "open my notes"` (macOS synthetic voice).
