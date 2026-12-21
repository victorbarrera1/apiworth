import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from apiworth.cli import main
from apiworth.cost import analyse, price_agent, price_chat, what_if
from apiworth.exports import Conversation, Message, load
from apiworth.prices import PriceBook, plan_price

ROOT = Path(__file__).resolve().parent.parent
T = datetime(2026, 11, 3, tzinfo=timezone.utc)
book = PriceBook()


def conv(*turns, source="chatgpt", model="gpt-6.2-sol", created=T):
    messages = [Message(role, text, created, model if role == "assistant" else None, kind) for role, text, kind in turns]
    return Conversation(source=source, id="c", title="t", messages=messages, created=created)


def test_resolve_app_model_names():
    assert book.resolve("gpt-6-2-sol").model == "gpt-6.2-sol"
    assert book.resolve("gpt-6-3-astra-thinking").model == "gpt-6.3-astra"
    assert book.resolve("claude-sonnet-5-6-20261101").model == "claude-sonnet-5-6"
    assert book.resolve("gpt-4o").model == "gpt-4o"
    assert book.resolve("gpt-4o-mini").model == "gpt-4o-mini"
    assert book.resolve("some-new-model") is None
    assert book.resolve(None) is None


def test_new_claude_tokenizer_costs_more_tokens():
    assert book.get("claude-sonnet-5-6").tokenizer == 1.3
    assert book.get("claude-sonnet-4-6").tokenizer == 1.0


def test_price_overrides(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"models": {"gpt-6.2-sol": {"input": 1}, "my-local": {"input": 0, "output": 0}}}))
    custom = PriceBook.from_file(path)
    assert custom.get("gpt-6.2-sol").input == 1
    assert custom.get("gpt-6.2-sol").output == 10
    assert custom.get("my-local").output == 0


def test_plans():
    assert plan_price("chatgpt-plus")[1] == 20
    assert plan_price("$42")[1] == 42
    with pytest.raises(ValueError):
        plan_price("gold")


def test_context_is_resent_every_request():
    price = book.get("gpt-6.2-sol")
    text = "x" * 4000  # 1,000 tokens
    one = price_chat(conv(("user", text, "text"), ("assistant", text, "text")), price, overhead=0)
    assert one.requests == 1 and one.input == 1000 and one.output == 1000
    three = price_chat(conv(*[t for _ in range(3) for t in (("user", text, "text"), ("assistant", text, "text"))]), price, overhead=0)
    # request inputs: 1k, then 3k, then 5k
    assert three.requests == 3
    assert three.input == 9000
    assert three.high == pytest.approx((9000 * 2 + 3000 * 10) / 1e6)
    # with caching, only the new user message and the previous reply are fresh
    assert three.fresh == 5000 and three.cached == 4000
    assert three.low < three.high


def test_reasoning_is_output_but_not_resent():
    price = book.get("gpt-6.2-sol")
    usage = price_chat(
        conv(
            ("user", "x" * 400, "text"),
            ("assistant", "y" * 400, "reasoning"),
            ("assistant", "z" * 400, "text"),
            ("user", "x" * 400, "text"),
            ("assistant", "z" * 400, "text"),
        ),
        price,
        overhead=0,
    )
    assert usage.requests == 2
    assert usage.output == 300
    assert usage.input == 100 + 300  # second request: user, reply, user (no reasoning)


def test_overhead_and_instructions_count_as_input():
    price = book.get("gpt-6.2-sol")
    usage = price_chat(
        conv(("system", "i" * 400, "instructions"), ("user", "x" * 400, "text"), ("assistant", "y", "text")), price, overhead=500
    )
    assert usage.input == 500 + 100 + 100


def test_agent_logs_use_recorded_tokens():
    claude_code = Conversation(
        "claude-code",
        "s",
        "t",
        [
            Message(
                "assistant",
                "done",
                T,
                "claude-sonnet-5-6",
                usage={"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 10000, "cache_creation_input_tokens": 400},
            )
        ],
    )
    usage, unknown = price_agent(claude_code, book)
    assert usage.exact and not unknown
    assert usage.low == pytest.approx((1500 * 2 + 10000 * 0.2 + 100 * 10) / 1e6)
    codex = Conversation(
        "codex",
        "r",
        "t",
        [
            Message(
                "assistant",
                "",
                T,
                "gpt-9-new",
                kind="usage",
                usage={"input_tokens": 5000, "cached_input_tokens": 4000, "output_tokens": 50},
            )
        ],
    )
    usage, unknown = price_agent(codex, book)
    assert unknown == {"gpt-9-new": 1}
    assert usage.fresh == 1000 and usage.cached == 4000


def test_analyse_groups_by_month_and_flags_unknown_models():
    convs = [
        conv(("user", "hi there", "text"), ("assistant", "hello", "text"), model="gpt-77"),
        conv(("user", "hi there", "text"), ("assistant", "hello", "text"), created=datetime(2026, 12, 1, tzinfo=timezone.utc)),
    ]
    reports = analyse(convs, book)
    chatgpt = reports["chatgpt"]
    assert list(chatgpt.months) == ["2026-11", "2026-12"]
    assert chatgpt.unknown_models == {"gpt-77": 1}
    forced = analyse(convs, book, models={"chatgpt": "gpt-6-luna"})
    assert forced["chatgpt"].models == {"gpt-6-luna": 2}
    assert analyse(convs, book, since=datetime(2026, 11, 15, tzinfo=timezone.utc))["chatgpt"].chats == 1


def test_what_if_skips_agent_logs():
    convs = [conv(("user", "hi", "text"), ("assistant", "yo", "text")), Conversation("codex", "r", "t", [])]
    assert set(what_if(convs, book, "gpt-6-luna")) == {"chatgpt"}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("demo_exports", ROOT / "scripts" / "demo_exports.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dest = tmp_path_factory.mktemp("exports")
    module.build(dest)
    return dest


def test_demo_end_to_end(demo, capsys):
    assert main([str(demo)]) == 0
    out = capsys.readouterr().out
    assert "ChatGPT + Codex on ChatGPT Plus ($20.00/month)" in out
    assert "Claude + Claude Code on Claude Pro" in out
    assert 'Most expensive chat: "Proposal review"' in out


def test_demo_json_and_plan_flags(demo, capsys):
    assert main(["check", str(demo), "--json", "--plan", "chatgpt=chatgpt-pro", "--plan", "claude=50", "--compare", "gpt-6-luna"]) == 0
    data = json.loads(capsys.readouterr().out)
    subs = {s["subscription"]: s for s in data["subscriptions"]}
    assert subs["chatgpt"]["plan_monthly_usd"] == 100
    assert subs["claude"]["plan_monthly_usd"] == 50
    assert subs["claude"]["tokens"]["claude-code"]["exact"] is True
    november = next(m for m in subs["chatgpt"]["months"] if m["month"] == "2026-11")
    assert november["api_high_usd"] > november["api_low_usd"] > 1
    assert list(data["compare"]) == ["gpt-6-luna"]


def test_cli_errors(demo, tmp_path):
    with pytest.raises(SystemExit):
        main(["check"])
    with pytest.raises(SystemExit):
        main([str(demo), "--plan", "netflix=20"])
    with pytest.raises(SystemExit):
        main([str(demo), "--model", "chatgpt=gpt-unknown"])
    with pytest.raises(SystemExit):
        main([str(tmp_path)])


def test_prices_command(capsys):
    assert main(["prices"]) == 0
    out = capsys.readouterr().out
    assert "gpt-6.2-sol" in out and "https://developers.openai.com/api/docs/pricing" in out


def test_loaded_demo_has_every_app(demo):
    sources = {c.source for c in load([demo]).conversations}
    assert sources == {"chatgpt", "claude", "gemini", "claude-code", "codex"}
