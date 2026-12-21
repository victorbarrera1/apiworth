# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-21

### Added

- Readers for ChatGPT, Claude and Gemini exports, and for Claude Code and Codex session logs.
- Price table for OpenAI, Anthropic and Google models and for the consumer plans, with sources and
  the date they were checked, and `--prices` to override it.
- Request-by-request pricing of chat history, counting the context each new message sends again,
  as a range with and without prompt caching.
- Exact pricing of Claude Code and Codex logs from their recorded token counts.
- Monthly report per subscription with the plan price, the months the plan paid off, the most
  expensive chat, and the same history on cheaper models.
- `apiworth prices` and `--json` output.
