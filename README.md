# apiworth

**Is your $20 AI plan worth it? apiworth prices your real ChatGPT, Claude and Gemini history at today's API rates and puts it next to what you pay.**

![apiworth reads six months of chat exports and Claude Code and Codex logs, prices every month at API rates and compares it with each plan](docs/demo.gif)

[![ci](https://github.com/victorbarrera1/apiworth/actions/workflows/ci.yml/badge.svg)](https://github.com/victorbarrera1/apiworth/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)
![offline](https://img.shields.io/badge/runs-offline-brightgreen)

Online calculators ask you to guess how many messages you send. You don't have to guess: every app lets
you export your history. apiworth reads those exports and answers three questions:

- **What would my chats have cost through the API**, month by month, at current prices?
- **Is my plan cheaper or more expensive than that?** Per subscription, with the months where the plan paid off.
- **What would the same chats cost on a cheaper model?**

It does this the way the API actually bills: a chat app sends the whole conversation back with every
new message, so the tenth reply in a long chat costs much more than the first. apiworth replays each chat
request by request and gives a range, from "everything earlier was cached" to "nothing was cached".
For Claude Code and Codex it uses the exact token counts the tools record.

Everything runs on your machine. No dependencies, no network.

## Install

```bash
pipx install git+https://github.com/victorbarrera1/apiworth
```

`uv tool install git+https://github.com/victorbarrera1/apiworth` works too. Python 3.10 or newer.

## Use it

1. Export your history:
   - **ChatGPT**: Settings → Data controls → Export data (`.zip`).
   - **Claude**: Settings → Privacy → Export data (`.zip` or `conversations.json`).
   - **Gemini**: [Google Takeout](https://takeout.google.com) → My Activity → Gemini Apps.
   - **Claude Code and Codex**: add `--local` to read `~/.claude/projects` and `~/.codex/sessions`.
2. Run apiworth on the files:

```bash
apiworth ~/Downloads/chatgpt-export.zip ~/Downloads/claude-export.zip --local
```

```text
ChatGPT + Codex on ChatGPT Plus ($20.00/month)
  At API prices: $1.97–$5.72 a month on average. Paying per use would save you about $14.28–$18.03 a month.
  month     chats  requests  input    output   API cost      plan
  2026-10      12        44    396k     21k   $1.20–$3.40   $20.00
  2026-11      23       174    1.9M    108k   $5.92–$18.53  $20.00
  Most expensive chat: "Proposal review" ($4.13). Long chats are where API cost grows.

The same chats on cheaper API models (a month on average):
  gpt-6.1-terra      ChatGPT $0.17–$0.46   Claude $0.02–$0.04   Gemini $0.01
```

Claude Code is counted with your Claude plan and Codex with your ChatGPT plan, because that is where
their usage comes from.

## Options

```text
apiworth [check] PATH... [--local] [--plan APP=PLAN] [--model APP=MODEL] [--compare MODEL]
                         [--since YYYY-MM-DD] [--overhead TOKENS] [--prices FILE] [--json]
apiworth prices [--prices FILE]
```

- `--plan chatgpt=chatgpt-pro`, `--plan claude=100`: your plan, by id or monthly price. Defaults: ChatGPT Plus,
  Claude Pro, Google AI Pro. `apiworth prices` lists the ids.
- `--model claude=claude-opus-5-6`: price an app's chats on a specific model. ChatGPT exports name the
  model of each reply; Claude and Gemini exports do not, so they use a default you can change.
- `--compare MODEL`: add a model to the "cheaper models" list (repeatable).
- `--overhead TOKENS`: what the app adds to every request (system prompt, memory, tools). Default 2,000.
- `--prices my-prices.json`: override or add prices, for example
  `{"models": {"gpt-6.2-sol": {"input": 1.5}, "my-model": {"input": 0.5, "output": 2}}}`.
- `--json`: everything as data.

## Where the prices come from

`apiworth prices` prints the table with its sources. Standard-tier prices per million tokens were read on
2026-12-21 from [OpenAI](https://developers.openai.com/api/docs/pricing),
[Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) and
[Google](https://aistudio.google.com/docs/pricing); plan prices from
[chatgpt.com/pricing](https://chatgpt.com/pricing), [claude.com/pricing](https://claude.com/pricing) and
[gemini.google/subscriptions](https://gemini.google/subscriptions/). Anthropic notes that Claude 4.7 and later
use about 30% more tokens for the same text; apiworth applies that factor to those models.

## What the estimate leaves out

- Token counts are estimated from the exported text at about four characters per token (one per character
  for Chinese, Japanese and Korean). Expect ±20%.
- Images, voice, file processing, web search and hidden reasoning tokens are not in the exports, so they are
  not priced. If you use them a lot, the plan is worth more than this shows.
- A plan gives you an app, limits that reset, and features such as deep research or image generation. The API
  gives you none of that by itself: you need a client, and you pay for what you use.

## Similar tools

| | apiworth | Online plan-vs-API calculators | chatgpt-cost-estimator (2023) | ccusage |
| --- | --- | --- | --- | --- |
| Uses your real history | yes | no, you guess | yes | yes |
| ChatGPT, Claude, Gemini | all three | varies | ChatGPT only | no |
| Claude Code and Codex | yes, exact tokens | no | no | Claude Code |
| Counts the resent context | yes, with and without caching | no | no | yes |
| Current prices, editable | yes | varies | fixed GPT-4 Turbo | yes |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Price updates are welcome: change `src/apiworth/prices.py` with the
source URL and the date you checked it.

## License

[MIT](LICENSE)
