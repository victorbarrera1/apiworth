"""Command line: ``apiworth [check|prices] EXPORT...``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .cost import APP_NAMES, OVERHEAD_TOKENS, AppReport, analyse, what_if
from .exports import SOURCES, default_local_paths, load
from .prices import CHEAP_MODELS, DEFAULT_PLAN, PLANS, PRICES_CHECKED, PriceBook, plan_price
from .prices import SOURCES as PRICE_SOURCES

COMMANDS = ("check", "prices")
SUBSCRIPTIONS = {"chatgpt": ["chatgpt", "codex"], "claude": ["claude", "claude-code"], "gemini": ["gemini"]}


class Style:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.enabled else text

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)


def _style(stream) -> Style:
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return Style(False)
    return Style(bool(os.environ.get("FORCE_COLOR")) or (hasattr(stream, "isatty") and stream.isatty()))


def _money(value: float) -> str:
    if value < 0.995:
        return f"${value:.2f}"
    return f"${value:,.0f}" if value >= 100 else f"${value:.2f}"


def _range(low: float, high: float) -> str:
    return _money(low) if abs(high - low) < 0.005 else f"{_money(low)}–{_money(high)}"


def _tokens(value: float) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1000:
        return f"{value / 1000:.0f}k"
    return f"{value:.0f}"


def _pairs(values: list[str] | None, what: str) -> dict[str, str]:
    out = {}
    for value in values or []:
        app, sep, rest = value.partition("=")
        if not sep or app not in SOURCES:
            raise SystemExit(f"apiworth: --{what} takes APP=VALUE with APP one of {', '.join(SOURCES)} (got {value!r})")
        out[app] = rest
    return out


def _date(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a date (use YYYY-MM-DD): {value}") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="apiworth",
        description="What your ChatGPT, Claude and Gemini chats would cost at today's API prices, next to what you pay for the plan.",
    )
    parser.add_argument("--version", action="version", version=f"apiworth {__version__}")
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="price your history and compare it with your plans (default)")
    check.add_argument("paths", nargs="*", help="export files, folders or .zip archives")
    check.add_argument("--local", action="store_true", help="also read Claude Code and Codex logs on this machine")
    check.add_argument(
        "--plan", action="append", metavar="APP=PLAN", help="your plan per app, by id (chatgpt=chatgpt-pro) or monthly price (claude=100)"
    )
    check.add_argument("--model", action="append", metavar="APP=MODEL", help="price an app's chats on this API model")
    check.add_argument(
        "--compare", action="append", metavar="MODEL", help=f"also price the chats on this model (default: {', '.join(CHEAP_MODELS)})"
    )
    check.add_argument(
        "--overhead",
        type=int,
        default=OVERHEAD_TOKENS,
        metavar="TOKENS",
        help=f"tokens a chat app adds to every request (default {OVERHEAD_TOKENS})",
    )
    check.add_argument("--since", type=_date, metavar="DATE", help="only chats started on or after this date")
    check.add_argument("--prices", type=Path, metavar="FILE", help="JSON file with your own prices per model")
    check.add_argument("--json", action="store_true", help="print JSON instead of a report")
    prices = sub.add_parser("prices", help="show the prices and plans apiworth uses")
    prices.add_argument("--prices", type=Path, metavar="FILE", help="JSON file with your own prices per model")
    return parser


def _subscription_rows(reports: dict[str, AppReport], plans: dict[str, str]):
    for sub, apps in SUBSCRIPTIONS.items():
        present = [reports[a] for a in apps if a in reports]
        if not present:
            continue
        plan_id = plans.get(sub) or next((plans[a] for a in apps if a in plans), None) or DEFAULT_PLAN[sub]
        try:
            plan_key, plan_cost, plan_label = plan_price(plan_id)
        except ValueError as exc:
            raise SystemExit(f"apiworth: {exc}") from exc
        months = sorted({m for r in present for m in r.months})
        by_month = {m: [0.0, 0.0] for m in months}
        for report in present:
            for key, month in report.months.items():
                by_month[key][0] += month.usage.low
                by_month[key][1] += month.usage.high
        yield sub, present, plan_key, plan_cost, plan_label, by_month


def report(reports: dict[str, AppReport], plans: dict[str, str], compares: dict[str, dict], style: Style) -> str:
    out = []
    first = min((m for r in reports.values() for m in r.months if m != "unknown"), default="?")
    last = max((m for r in reports.values() for m in r.months if m != "unknown"), default="?")
    out.append(style.bold("apiworth") + style.dim(f" · your chats from {first} to {last}, priced at API rates of {PRICES_CHECKED}"))
    out.append("")
    for _sub, present, _, plan_cost, plan_label, by_month in _subscription_rows(reports, plans):
        n = max(len(by_month), 1)
        low = sum(v[0] for v in by_month.values()) / n
        high = sum(v[1] for v in by_month.values()) / n
        paid_off = [m for m, (_, h) in by_month.items() if h >= plan_cost]
        if high < plan_cost:
            verdict = style.green(f"Paying per use would save you about {_range(plan_cost - high, plan_cost - low)} a month")
        elif low > plan_cost:
            verdict = style.yellow("The plan is cheaper than the API for how you use it")
        else:
            verdict = style.yellow("It is close: the plan wins in heavy months, the API in light ones")
        apps = " + ".join(APP_NAMES[r.app] for r in present)
        out.append(style.bold(f"{apps} on {plan_label} ({_money(plan_cost)}/month)"))
        out.append(f"  At API prices: {_range(low, high)} a month on average. {verdict}.")
        out.append(style.dim("  month     chats  requests  input    output   API cost      plan"))
        for key in by_month:
            chats = sum(r.months[key].chats for r in present if key in r.months)
            requests = sum(r.months[key].usage.requests for r in present if key in r.months)
            inp = sum(r.months[key].usage.input for r in present if key in r.months)
            outp = sum(r.months[key].usage.output for r in present if key in r.months)
            cost = _range(*by_month[key])
            mark = style.yellow(" ◀ plan paid off") if key in paid_off else ""
            out.append(
                f"  {key:<8}  {chats:>5}  {requests:>8}  {_tokens(inp):>6}  {_tokens(outp):>6}   {cost:<12}  {_money(plan_cost)}{mark}"
            )
        for r in present:
            if r.unknown_models:
                names = ", ".join(f"{m} ({c})" for m, c in r.unknown_models.most_common(5))
                out.append(style.dim(f"  {APP_NAMES[r.app]}: no price for {names}; priced as the default model. Add them with --prices."))
        heavy = max((pair for r in present for pair in r.longest), key=lambda p: p[0], default=None)
        if heavy and heavy[0] > 0.5:
            out.append(
                style.dim(f'  Most expensive chat: "{heavy[1].title[:50]}" ({_money(heavy[0])}). Long chats are where API cost grows.')
            )
        out.append("")
    if compares:
        out.append(style.bold("The same chats on cheaper API models (a month on average):"))
        for model, per_app in compares.items():
            parts = [f"{APP_NAMES[app]} {_range(low / months, high / months)}" for app, (low, high, months) in sorted(per_app.items())]
            out.append(f"  {model:<18} " + "   ".join(parts))
        out.append("")
    out.append(
        style.dim(
            "Estimates from your exported text (about 4 characters per token). Images, voice, web search and "
            "hidden reasoning are not priced, so heavy users of those should add a margin."
        )
    )
    return "\n".join(out)


def to_json(reports: dict[str, AppReport], plans: dict[str, str], compares: dict[str, dict]) -> str:
    data = {"prices_checked": PRICES_CHECKED, "subscriptions": [], "compare": {}}
    for sub, present, plan_key, plan_cost, plan_label, by_month in _subscription_rows(reports, plans):
        data["subscriptions"].append(
            {
                "subscription": sub,
                "plan": plan_key,
                "plan_label": plan_label,
                "plan_monthly_usd": plan_cost,
                "apps": [r.app for r in present],
                "months": [{"month": k, "api_low_usd": round(v[0], 4), "api_high_usd": round(v[1], 4)} for k, v in by_month.items()],
                "models": {r.app: dict(r.models) for r in present},
                "unknown_models": {r.app: dict(r.unknown_models) for r in present if r.unknown_models},
                "tokens": {
                    r.app: {
                        "input": round(r.total.input),
                        "output": round(r.total.output),
                        "requests": r.total.requests,
                        "exact": r.total.exact,
                    }
                    for r in present
                },
            }
        )
    for model, per_app in compares.items():
        data["compare"][model] = {
            app: {"monthly_low_usd": round(lo / m, 4), "monthly_high_usd": round(hi / m, 4)} for app, (lo, hi, m) in per_app.items()
        }
    return json.dumps(data, indent=2) + "\n"


def prices_table(book: PriceBook) -> str:
    lines = [
        f"API prices, USD per million tokens (standard tier, checked {PRICES_CHECKED})",
        "",
        f"  {'model':<22} {'input':>7} {'cached':>7} {'output':>7}",
    ]
    for price in sorted(book.prices.values(), key=lambda p: (p.provider, -p.input, p.model)):
        note = "  (~30% more tokens per text)" if price.tokenizer > 1 else ""
        lines.append(f"  {price.model:<22} {price.input:>7g} {price.cached:>7g} {price.output:>7g}{note}")
    lines += ["", "Plans, USD per month:", ""]
    lines += [f"  {key:<16} {cost:>7g}  {label}" for key, (_, cost, label) in PLANS.items()]
    lines += ["", "Sources:"] + [f"  {name}: {url}" for name, url in PRICE_SOURCES.items()]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in COMMANDS and argv[0] not in ("-h", "--help", "--version"):
        argv.insert(0, "check")
    args = _parser().parse_args(argv)
    if args.command is None:
        _parser().print_help()
        return 0
    try:
        book = PriceBook.from_file(args.prices)
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"apiworth: cannot read prices file: {exc}") from exc
    if args.command == "prices":
        print(prices_table(book))
        return 0
    paths = list(args.paths) + ([str(p) for p in default_local_paths()] if args.local else [])
    if not paths:
        raise SystemExit("apiworth: give an export file or folder, or use --local. Try: apiworth --help")
    models = _pairs(args.model, "model")
    plans = _pairs(args.plan, "plan")
    for model in list(models.values()) + list(args.compare or []):
        try:
            book.get(model)
        except KeyError as exc:
            raise SystemExit(f"apiworth: {exc.args[0]}") from exc
    loaded = load(paths)
    for warning in loaded.warnings:
        print(f"apiworth: {warning}", file=sys.stderr)
    if not loaded.conversations:
        raise SystemExit("apiworth: no conversations found in those files")
    reports = analyse(loaded.conversations, book, models, args.overhead, args.since)
    compares = {m: what_if(loaded.conversations, book, m, args.overhead, args.since) for m in (args.compare or CHEAP_MODELS)}
    compares = {m: v for m, v in compares.items() if v}
    if args.json:
        sys.stdout.write(to_json(reports, plans, compares))
    else:
        print(report(reports, plans, compares, _style(sys.stdout)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
