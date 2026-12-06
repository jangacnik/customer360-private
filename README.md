# Customer 360 Memory on Cognee

> Placeholder. Complete this file at the end of the build.

## Requirements

- [uv](https://docs.astral.sh/uv/) (it installs Python 3.14 automatically)
- An OpenAI API key (platform.openai.com). One key is used for the LLM and the embeddings.
- Pinned: `cognee==1.6.11` (see `uv.lock`)

## Setup

```bash
uv sync
cp .env.example .env   # fill in the values
```

## Environment variables

See `.env.example`. Copy it to `.env` and fill in `LLM_API_KEY` and `PII_HASH_KEY`. Required values: `CLAUDE.md` sections 6 and 7.

## Run

```bash
uv run python eval_runner.py --data data/ --expected data/expected_results.yaml --out results/
```

## Results

TODO: summary of `results/results.json` (checks, tokens, cost).
