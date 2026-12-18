# Debitor

Screen Danish mortgage bonds in the terminal. Compare borrower distributions, inspect scheduled cash flows and track announced prepayments by ISIN.

## Quick start

Use Python 3.10 or newer. From the repository root, run

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

**PostgreSQL** is the default. Set `DATABASE_URL` in your environment to a database you control. The first two commands download publications and bond terms and write them to that database.

```bash
python debitor_cli.py refresh
python debitor_cli.py reference
python debitor_cli.py tui
```

**Local XML** works without PostgreSQL. Place your own dated files in `Data/`, for example `2024-08-19_Nykredit.xml`. Run `python debitor_cli.py reference --source xml` while online to cache bond terms, then launch with `python debitor_cli.py tui --source xml`.

## Try a comparison

Type `give me 5-56` to find 5% bonds maturing in 2056. Follow up with `only Jyske` or `show their prepayments`. The default minimum outstanding is DKK 2 billion. Type `no minimum outstanding` to remove it.

In the results table, use **Space** to mark bonds and **C** to compare them. **Ctrl+K** returns to the question box, **Ctrl+D** opens data controls and **Ctrl+Q** quits.

For a single query, run `python debitor_cli.py ask "give me 5-56"`.

## Optional AI

Debitor understands common questions locally. For AI translation, install the [Codex CLI](https://developers.openai.com/codex/cli/) with npm and sign in with an account that has model access.

```bash
npm install -g @openai/codex
codex login
codex login status
python debitor_cli.py tui --llm
```

AI translation needs internet access. The default model is `gpt-6-luna`. If your account uses a different model, add `--llm-model MODEL` with its name. Omit `--llm` for local parsing.

The translation prompt includes your question, filters and selected ISINs. Debitor keeps calculations local and excludes database credentials and raw datasets from the prompt.

## More

- [Data sources, refresh errors and maturity dates](docs/data.md)
- [Rankings, comparisons, cash flows and prepayments](docs/analysis.md)
- Run `python debitor_cli.py --help` for options or `python -m unittest discover -s tests` for tests.
