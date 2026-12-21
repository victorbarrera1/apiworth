"""API prices and consumer plans, with where each number came from.

Prices are USD per million tokens at the standard (not batch or priority) tier, read from
each provider's official pricing page on the date in ``PRICES_CHECKED``. Prices change: run
``apiworth prices`` to see the table, and ``--prices my-prices.json`` to override any of it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

PRICES_CHECKED = "2026-12-21"
SOURCES = {
    "openai": "https://developers.openai.com/api/docs/pricing",
    "anthropic": "https://platform.claude.com/docs/en/about-claude/pricing",
    "google": "https://aistudio.google.com/docs/pricing",
    "chatgpt-plans": "https://chatgpt.com/pricing",
    "claude-plans": "https://claude.com/pricing",
    "google-plans": "https://gemini.google/subscriptions/",
}


@dataclass(frozen=True)
class Price:
    model: str
    provider: str
    input: float
    output: float
    cached: float
    tokenizer: float = 1.0  # tokens per "4 characters" relative to a typical tokenizer

    def cost(self, fresh: float, cached: float, output: float) -> float:
        return (fresh * self.input + cached * self.cached + output * self.output) / 1_000_000


# model id: (provider, input, output, cached input)
_TABLE = {
    # OpenAI, standard tier, short context
    "gpt-6.3-astra": ("openai", 8, 40, 0.4),
    "gpt-6.2-astra": ("openai", 8, 40, 0.4),
    "gpt-6-astra": ("openai", 10, 50, 1),
    "gpt-6.2-sol": ("openai", 2, 10, 0.1),
    "gpt-6.1-sol": ("openai", 2, 10, 0.1),
    "gpt-6-sol": ("openai", 2, 10, 0.2),
    "gpt-6.1-terra": ("openai", 1, 5, 0.05),
    "gpt-6-luna": ("openai", 0.1, 0.5, 0.01),
    "gpt-5.6-sol": ("openai", 5, 30, 0.5),
    "gpt-5.6-terra": ("openai", 2, 12, 0.2),
    "gpt-5.6-luna": ("openai", 0.2, 1.2, 0.02),
    "gpt-5.5": ("openai", 5, 30, 0.5),
    "gpt-5.5-pro": ("openai", 30, 180, 30),
    "gpt-5.4": ("openai", 2.5, 15, 0.25),
    "gpt-5.4-mini": ("openai", 0.75, 4.5, 0.075),
    "gpt-5.2": ("openai", 1.75, 14, 0.175),
    "gpt-5.1": ("openai", 1.25, 10, 0.125),
    "gpt-4.1": ("openai", 2, 8, 0.5),
    "gpt-4o": ("openai", 2.5, 10, 1.25),
    "gpt-4o-mini": ("openai", 0.15, 0.6, 0.075),
    # Anthropic (cache reads are 0.1x input)
    "claude-fable-5-2": ("anthropic", 8, 40, 0.8),
    "claude-opus-5-6": ("anthropic", 4, 20, 0.4),
    "claude-sonnet-5-6": ("anthropic", 2, 10, 0.2),
    "claude-haiku-5-5": ("anthropic", 0.1, 0.5, 0.01),
    "claude-opus-5-5": ("anthropic", 4, 20, 0.4),
    "claude-sonnet-5-5": ("anthropic", 2, 10, 0.2),
    "claude-opus-5": ("anthropic", 5, 25, 0.5),
    "claude-opus-4-8": ("anthropic", 5, 25, 0.5),
    "claude-sonnet-4-6": ("anthropic", 3, 15, 0.3),
    "claude-haiku-4-5": ("anthropic", 1, 5, 0.1),
    # Google, paid tier
    "gemini-4-carbon": ("google", 4, 20, 0.2),
    "gemini-4-neon": ("google", 3, 15, 0.15),
    "gemini-helium": ("google", 1.5, 7.5, 0.075),
    "gemini-4-hydrogen": ("google", 1.5, 7.5, 0.075),
    "gemini-3.8-flash": ("google", 0.75, 3.75, 0.075),  # introductory price until 2026-12-31
    "gemini-3.5-flash-lite": ("google", 0.3, 2.5, 0.03),
}

# Anthropic: "Claude 4.7 and later models ... produce approximately 30% more tokens for the same text."
_NEW_TOKENIZER = re.compile(r"^claude-(opus|sonnet|haiku|fable|mythos)-(4-[789]|5)")

DEFAULT_MODEL = {
    "chatgpt": "gpt-6.2-sol",
    "claude": "claude-sonnet-5-6",
    "gemini": "gemini-4-neon",
    "claude-code": "claude-sonnet-5-6",
    "codex": "gpt-6.2-sol",
}
CHEAP_MODELS = ["gpt-6.1-terra", "claude-haiku-5-5", "gemini-3.8-flash"]

# plan id: (app, monthly USD, label)
PLANS = {
    "chatgpt-go": ("chatgpt", 8, "ChatGPT Go"),
    "chatgpt-plus": ("chatgpt", 20, "ChatGPT Plus"),
    "chatgpt-pro": ("chatgpt", 100, "ChatGPT Pro (from)"),
    "claude-pro": ("claude", 17, "Claude Pro (billed yearly)"),
    "claude-max": ("claude", 100, "Claude Max"),
    "claude-ultra": ("claude", 200, "Claude Ultra"),
    "google-ai-plus": ("gemini", 4.99, "Google AI Plus"),
    "google-ai-pro": ("gemini", 19.99, "Google AI Pro"),
    "google-ai-ultra": ("gemini", 99.99, "Google AI Ultra 5x"),
}
DEFAULT_PLAN = {
    "chatgpt": "chatgpt-plus",
    "claude": "claude-pro",
    "gemini": "google-ai-pro",
    "claude-code": "claude-pro",
    "codex": "chatgpt-plus",
}


class PriceBook:
    def __init__(self, overrides: dict | None = None) -> None:
        self.prices: dict[str, Price] = {}
        for model, (provider, inp, out, cached) in _TABLE.items():
            self.prices[model] = Price(model, provider, inp, out, cached, 1.3 if _NEW_TOKENIZER.match(model) else 1.0)
        for model, row in (overrides or {}).items():
            base = self.prices.get(model)
            self.prices[model] = Price(
                model,
                row.get("provider", base.provider if base else "custom"),
                float(row.get("input", base.input if base else 0)),
                float(row.get("output", base.output if base else 0)),
                float(row.get("cached", row.get("input", base.cached if base else 0))),
                float(row.get("tokenizer", base.tokenizer if base else 1.0)),
            )

    @classmethod
    def from_file(cls, path: Path | None) -> PriceBook:
        if path is None:
            return cls()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data.get("models", data))

    def resolve(self, slug: str | None) -> Price | None:
        """Map a model name as an app writes it ("gpt-6-2-sol", "gpt-6.3-astra-thinking",
        "claude-sonnet-5-6-20261101") to a priced model."""
        if not slug:
            return None
        name = slug.strip().lower()
        candidates = [name, re.sub(r"(?<=\d)-(?=\d)", ".", name)]
        for candidate in list(candidates):
            for suffix in ("-thinking", "-instant", "-auto", "-reasoning", "-latest", "-preview", "-mini-high"):
                if candidate.endswith(suffix):
                    candidates.append(candidate[: -len(suffix)])
            candidates.append(re.sub(r"-\d{8}$", "", candidate))
        for candidate in candidates:
            if candidate in self.prices:
                return self.prices[candidate]
            dashed = candidate.replace(".", "-")
            if dashed in self.prices:
                return self.prices[dashed]
        best = None
        for model in self.prices:
            for candidate in candidates:
                if candidate.startswith(model) and (best is None or len(model) > len(best)):
                    best = model
        return self.prices[best] if best else None

    def get(self, model: str) -> Price:
        price = self.resolve(model)
        if price is None:
            raise KeyError(f"unknown model {model!r}; run `apiworth prices` for the list, or add it with --prices")
        return price


def plan_price(value: str) -> tuple[str, float, str]:
    """Accept a plan id ("chatgpt-plus") or a number of dollars ("20")."""
    if value in PLANS:
        _, price, label = PLANS[value]
        return value, float(price), label
    try:
        amount = float(value.lstrip("$"))
    except ValueError as exc:
        raise ValueError(f"unknown plan {value!r}; use one of {', '.join(PLANS)} or a monthly price like 20") from exc
    return f"${amount:g}", amount, f"${amount:g}/month"
