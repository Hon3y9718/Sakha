# Streaming fixtures

- `*/recorded_*` are real replies from the providers, made by `scripts/record_fixtures.py` on
  2026-12-22 (a plain question and a tool question, whole and streamed). They are what the
  adapters are checked against in `tests/models/test_recorded.py`.
- `*/stream_*.sse` are written by hand from each provider's published format. They stay because
  they exercise cases a recording will not, such as tool arguments cut at every position, and
  they are built so that each gives exactly the final response of the `reply_*.json` beside it.
- Anthropic has only hand-written fixtures: its account has no credit to record from.
