"""Price a chat history as if every message had gone through the API.

A chat app sends the whole conversation back to the model with every new message, so the
input of reply number *k* is everything said before it, plus the app's own instructions.
That is why long chats cost far more than their word count suggests, and why the estimate
comes as a range:

* **high**: no caching, every input token at the full input price;
* **low**: everything already sent earlier in the chat is read from the prompt cache at the
  cached-input price, and only the new message is fresh input.

Claude Code and Codex logs record the exact tokens of each request, so those are priced
from the recorded usage instead of estimated.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from .exports import Conversation, estimate_tokens
from .prices import DEFAULT_MODEL, Price, PriceBook

APP_NAMES = {"chatgpt": "ChatGPT", "claude": "Claude", "gemini": "Gemini", "claude-code": "Claude Code", "codex": "Codex"}
OVERHEAD_TOKENS = 2000  # system prompt, memory and tool definitions a chat app adds to every request


@dataclass
class Usage:
    requests: int = 0
    fresh: float = 0.0
    cached: float = 0.0
    output: float = 0.0
    low: float = 0.0
    high: float = 0.0
    exact: bool = False

    def add(self, other: Usage) -> None:
        self.requests += other.requests
        self.fresh += other.fresh
        self.cached += other.cached
        self.output += other.output
        self.low += other.low
        self.high += other.high
        self.exact = self.exact or other.exact

    @property
    def input(self) -> float:
        return self.fresh + self.cached


@dataclass
class Month:
    key: str
    chats: int = 0
    usage: Usage = field(default_factory=Usage)


@dataclass
class AppReport:
    app: str
    months: dict[str, Month] = field(default_factory=dict)
    models: Counter = field(default_factory=Counter)
    unknown_models: Counter = field(default_factory=Counter)
    longest: list[tuple[float, Conversation]] = field(default_factory=list)

    @property
    def total(self) -> Usage:
        total = Usage()
        for month in self.months.values():
            total.add(month.usage)
        return total

    @property
    def chats(self) -> int:
        return sum(m.chats for m in self.months.values())

    def monthly(self) -> tuple[float, float]:
        if not self.months:
            return 0.0, 0.0
        n = len(self.months)
        return self.total.low / n, self.total.high / n


def _month(when: datetime | None) -> str:
    return when.strftime("%Y-%m") if when else "unknown"


def price_chat(conv: Conversation, price: Price, overhead: int = OVERHEAD_TOKENS) -> Usage:
    """Estimate one chat-app conversation, replaying it request by request.

    A request starts at the first assistant message after anything else (a user message,
    a tool result). Everything said before it is input; the assistant's reply, its reasoning
    and its tool calls are output. Reasoning is not sent back on the next request."""
    usage = Usage()
    context = float(overhead) * price.tokenizer
    pending = context
    in_turn = False
    for message in conv.messages:
        if not message.text:
            continue
        tokens = estimate_tokens(message.text) * price.tokenizer
        if message.role == "assistant":
            if not in_turn:
                cached = context - pending
                usage.requests += 1
                usage.fresh += pending
                usage.cached += cached
                usage.low += price.cost(pending, cached, 0)
                usage.high += price.cost(context, 0, 0)
                pending = 0.0
                in_turn = True
            usage.output += tokens
            usage.low += price.cost(0, 0, tokens)
            usage.high += price.cost(0, 0, tokens)
            if message.kind != "reasoning":
                context += tokens
                pending += tokens  # new to the cache on the next request
        else:
            in_turn = False
            context += tokens
            pending += tokens
    return usage


def price_agent(conv: Conversation, prices: PriceBook) -> tuple[Usage, Counter]:
    """Price Claude Code and Codex logs from the usage they recorded."""
    usage = Usage(exact=True)
    unknown: Counter = Counter()
    for message in conv.messages:
        if not message.usage:
            continue
        model = message.model or DEFAULT_MODEL[conv.source]
        price = prices.resolve(model)
        if price is None:
            unknown[model] += 1
            price = prices.get(DEFAULT_MODEL[conv.source])
        u = message.usage
        if conv.source == "codex":
            cached = float(u.get("cached_input_tokens") or 0)
            fresh = float(u.get("input_tokens") or 0) - cached
        else:
            cached = float(u.get("cache_read_input_tokens") or 0)
            fresh = float(u.get("input_tokens") or 0) + 1.25 * float(u.get("cache_creation_input_tokens") or 0)
        output = float(u.get("output_tokens") or 0)
        cost = price.cost(fresh, cached, output)
        usage.requests += 1
        usage.fresh += fresh
        usage.cached += cached
        usage.output += output
        usage.low += cost
        usage.high += cost
    return usage, unknown


def analyse(
    conversations: list[Conversation],
    prices: PriceBook,
    models: dict[str, str] | None = None,
    overhead: int = OVERHEAD_TOKENS,
    since: datetime | None = None,
) -> dict[str, AppReport]:
    models = models or {}
    reports: dict[str, AppReport] = {}
    for conv in conversations:
        when = conv.created or next((m.time for m in conv.messages if m.time), None)
        if since and when and when < since:
            continue
        report = reports.setdefault(conv.source, AppReport(conv.source))
        if conv.source in ("claude-code", "codex"):
            usage, unknown = price_agent(conv, prices)
            report.unknown_models.update(unknown)
            for message in conv.messages:
                if message.usage and message.model:
                    report.models[message.model] += 1
        else:
            forced = models.get(conv.source)
            slug = forced or next((m.model for m in conv.messages if m.role == "assistant" and m.model), None)
            price = prices.resolve(slug) if slug else None
            if price is None:
                if slug and not forced:
                    report.unknown_models[slug] += 1
                price = prices.get(models.get(conv.source) or DEFAULT_MODEL[conv.source])
            report.models[price.model] += 1
            usage = price_chat(conv, price, overhead)
        month = report.months.setdefault(_month(when), Month(_month(when)))
        month.chats += 1
        month.usage.add(usage)
        report.longest.append((usage.high, conv))
    for report in reports.values():
        report.longest = sorted(report.longest, key=lambda pair: -pair[0])[:3]
        report.months = dict(sorted(report.months.items()))
    return reports


def what_if(
    conversations: list[Conversation], prices: PriceBook, model: str, overhead: int = OVERHEAD_TOKENS, since: datetime | None = None
) -> dict[str, tuple[float, float, int]]:
    """The same chat-app history priced on one other model, per app: (low, high, months)."""
    price = prices.get(model)
    totals: dict[str, list] = defaultdict(lambda: [0.0, 0.0, set()])
    for conv in conversations:
        if conv.source in ("claude-code", "codex"):
            continue
        when = conv.created
        if since and when and when < since:
            continue
        usage = price_chat(conv, price, overhead)
        row = totals[conv.source]
        row[0] += usage.low
        row[1] += usage.high
        row[2].add(_month(when))
    return {app: (low, high, len(months) or 1) for app, (low, high, months) in totals.items()}
