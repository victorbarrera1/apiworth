# Contributing to apiworth

Thanks for helping. The most useful contribution is **an export that apiworth reads wrong**: the apps
change their export formats without notice. Open an issue with the JSON *keys* of one conversation
(replace every text value with `"x"`). Please never attach a real export: it holds your whole history.

## Set up

```bash
git clone https://github.com/victorbarrera1/apiworth
cd apiworth
python -m venv .venv && . .venv/bin/activate
pip install -e . pytest ruff
python -m pytest -q
```

`python scripts/demo_exports.py ./demo-exports` builds a synthetic six-month history in every
supported format, so you can try changes without touching your own data.

## Branches

The project uses git flow:

- `main` holds released versions only, each with a tag (`v0.1.0`).
- `develop` is where work comes together.
- Start new work on `feature/<short-name>` from `develop`, and open the pull request against `develop`.
- Bug fixes for a release go on `fix/<short-name>`.
- Releases are cut on `release/<version>`, merged into `main` and tagged, then merged back into `develop`.

Merges use `git merge --no-ff` so each feature stays visible in the history.

## Commits

Small commits, one topic each, in the form `type(scope): description`, for example
`fix(claude): read conversations that use "messages" instead of "chat_messages"`.
Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`. Keep each commit green.

## Rules for the code

- No runtime dependencies. Standard library only, Python 3.10+.
- Nothing leaves the machine: no network calls, no telemetry.
- Every price in prices.py has a source URL and a check date. Update both together.
- An estimate must say what it does not count (images, voice, web search, hidden reasoning).
- Tests use synthetic data only. Fake secrets are assembled at run time so the repository never holds
  a string that looks like a real key.

## Before you open a pull request

```bash
ruff format src tests scripts
ruff check src tests scripts
python -m pytest -q
```

If you change the output, regenerate the demo with `pip install pillow && python scripts/demo_gif.py`.
