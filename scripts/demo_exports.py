"""Build a realistic, fully synthetic chat history in the real export formats.

Six months of one fictional person (Sam, a freelance marketer who also codes) using
ChatGPT, Claude, Gemini, Claude Code and Codex. Used by the tests and by the demo GIF.
Secrets in it are fake and are assembled at run time, so no key-like string is stored
in the repository itself.

    python scripts/demo_exports.py ./demo-exports
"""

from __future__ import annotations

import json
import random
import sys
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

START = datetime(2026, 6, 22, 9, 0, tzinfo=timezone.utc)
DAYS = 180

SENTENCES = [
    "The short answer is that it depends on how often you send it and to whom.",
    "Here is a cleaner version that keeps your meaning but reads more naturally.",
    "I kept the numbers exactly as you wrote them and only changed the wording.",
    "The main risk is that the reader stops before the second paragraph.",
    "If you want, I can also prepare a shorter variant for mobile readers.",
    "This works because the first sentence tells the reader what to do next.",
    "Two things stand out: the deadline is vague and the price is buried.",
    "Below is the revised text, followed by a short note on what changed.",
    "You can reuse the same structure for the other clients on your list.",
    "The error comes from a missing environment variable in production.",
    "Run the migration first, then restart the worker so it picks up the change.",
    "I would keep the subject line under fifty characters so it is not cut off.",
    "The tone is friendly without being casual, which suits a first contact.",
    "Most of the cost here comes from the images, not from the text itself.",
    "A simple table would make the comparison easier to scan.",
]

PAYLOADS = [
    "Hola equipo, les escribo para confirmar la reunión del jueves. Traigan los números del trimestre "
    "y la propuesta de precios para el cliente nuevo. Si alguien no puede, avísenme hoy.",
    "Estimado cliente, adjunto la cotización actualizada. El valor incluye diseño, desarrollo y dos meses "
    "de soporte. Quedo atento a sus comentarios para coordinar el inicio del proyecto.",
    "Our quarterly report shows revenue up 12 percent, churn down to 3.1 percent and a new partnership "
    "with two retailers in Lima. Hiring is paused until March while we review the budget.",
    "The new onboarding flow cut the time to first purchase from four days to under two. Support tickets "
    "about passwords dropped by half after we added magic links. Mobile still lags desktop.",
    "Querida Ana, gracias por la paciencia con la entrega. Tuvimos un problema con el proveedor pero el "
    "pedido sale mañana temprano y te llega el lunes. Te debo un café.",
    "Meeting notes: launch moved to the 14th, Priya owns the landing page, Tom owns the email sequence, "
    "budget for ads stays at 2,000 per month, next check-in on Friday.",
]

TOPICS = [
    "remote work",
    "pricing your services",
    "AI tools for small shops",
    "client onboarding",
    "burnout",
    "writing better briefs",
    "the first year freelancing",
    "saying no to clients",
]
THINGS = ["coffee shop", "newsletter", "podcast about design", "bakery in Santiago", "cycling app", "plant shop"]
ERRORS = [
    "TypeError: Cannot read properties of undefined (reading 'map')\n    at ProductList (ProductList.jsx:14:22)",
    'psycopg2.OperationalError: connection to server at "db" failed: FATAL: password authentication failed',
    "ModuleNotFoundError: No module named 'stripe'",
    "Error: listen EADDRINUSE: address already in use :::3000",
]
THREAD_QUESTIONS = [
    "Can you put that in a table?",
    "What would that cost per month?",
    "And for a client outside Chile?",
    "Give me a version I can send today",
    "What are the risks?",
    "Can you add an example?",
    "Which option would you pick?",
    "How long would that take?",
    "Can you put that in a table please",
]
ONE_OFFS = [
    "What is a good way to price a website for a small restaurant?",
    "Can you explain the difference between VAT and sales tax for a freelancer?",
    "Help me plan a 3 day trip to Valparaíso on a small budget",
    "How do I set up a cron job that runs every Monday at 8am?",
    "What should a simple freelance contract include?",
    "Give me a weekly workout plan for someone who sits all day",
    "How do I ask a client to pay an overdue invoice politely?",
    "Compare Notion and Obsidian for keeping client notes",
    "What is the best way to back up a small Postgres database?",
    "Draft a polite reply declining a project that pays too little",
    "Explain how prompt caching works in simple terms",
    "Which payment provider is easiest for a shop in Chile?",
]

TEMPLATES = [
    ("Translate this to English and keep the tone:\n\n{p}", 26),
    ("Translate this into English, keep the same tone:\n\n{p}", 6),
    ("Rewrite this email so it sounds friendly but professional:\n\n{p}", 18),
    ("Summarize this in {n} bullet points:\n\n{p}", 21),
    ("Write a LinkedIn post about {topic}. Keep it under 150 words.", 11),
    ("Explain this error and how to fix it:\n\n```\n{e}\n```", 12),
    ("Give me 10 name ideas for a {thing}", 7),
]
FOLLOW_UPS = [
    ("make it shorter", 15),
    ("Make it shorter please", 4),
    ("answer in Spanish", 9),
    ("respond in Spanish please", 3),
    ("no bullet points, just prose", 6),
    ("don't use em dashes", 7),
]


def _fake(prefix: str, length: int, rng: random.Random, alphabet: str = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789") -> str:
    return prefix + "".join(rng.choice(alphabet) for _ in range(length))


def fake_secrets(rng: random.Random) -> dict[str, str]:
    """Fake credentials, built from pieces so the source never contains a full key."""
    upper = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    return {
        "openai": _fake("sk-" + "proj-", 48, rng),
        "aws_id": _fake("AK" + "IA", 16, rng, upper),
        "aws_secret": _fake("", 40, rng, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/+"),
        "stripe": _fake("sk_" + "live_", 24, rng),
        "github": _fake("gh" + "p_", 36, rng),
        "anthropic": _fake("sk-" + "ant-" + "api03-", 60, rng),
        "pg_password": "Tr0ub4dor-" + str(rng.randint(1000, 9999)),
        "password": "Hunter2-" + str(rng.randint(2020, 2029)) + "!",
    }


def _reply(rng: random.Random, low: int = 3, high: int = 9) -> str:
    return " ".join(rng.choice(SENTENCES) for _ in range(rng.randint(low, high)))


def _when(rng: random.Random) -> datetime:
    return START + timedelta(days=rng.uniform(0, DAYS), hours=rng.uniform(0, 10))


def _fill(template: str, rng: random.Random) -> str:
    return template.format(
        p=rng.choice(PAYLOADS), n=rng.choice([3, 5, 5, 5]), topic=rng.choice(TOPICS), e=rng.choice(ERRORS), thing=rng.choice(THINGS)
    )


def plan(seed: int = 7) -> list[dict]:
    """A list of neutral conversations: {app, start, turns: [(role, text)], title, model}."""
    rng = random.Random(seed)
    secrets = fake_secrets(rng)
    convs: list[dict] = []
    apps = ["chatgpt"] * 6 + ["claude"] * 3 + ["gemini"]

    def new(app: str, first: str, title: str | None = None) -> dict:
        conv = {
            "app": app,
            "start": _when(rng),
            "turns": [("user", first), ("assistant", _reply(rng))],
            "title": title or first.splitlines()[0][:48],
        }
        convs.append(conv)
        return conv

    for template, count in TEMPLATES:
        for _ in range(count):
            new(rng.choice(apps), _fill(template, rng))
    for text in ONE_OFFS * 2:
        conv = new(rng.choice(apps), text)
        for _ in range(rng.randint(1, 8)):  # long back-and-forth threads
            conv["turns"] += [("user", rng.choice(THREAD_QUESTIONS)), ("assistant", _reply(rng, 6, 16))]
    for text, count in FOLLOW_UPS:
        candidates = [c for c in convs if c["app"] != "gemini"]
        for conv in rng.sample(candidates, count):
            conv["turns"] += [("user", text), ("assistant", _reply(rng, 2, 5))]

    # A few long working sessions: a big document pasted once, then many rounds of edits.
    for i in range(6):
        doc = " ".join(rng.choice(PAYLOADS) for _ in range(60))
        conv = new("chatgpt", "Here is our full proposal draft, review it section by section:\n\n" + doc, "Proposal review")
        conv["start"] = START + timedelta(days=130 + i * 5)
        conv["model_hint"] = "gpt-6-3-astra-thinking"
        for _ in range(rng.randint(18, 30)):
            conv["turns"] += [("user", rng.choice(THREAD_QUESTIONS)), ("assistant", _reply(rng, 25, 45))]

    # Things that should never have gone into a chat.
    new(
        "chatgpt",
        "Why does my app say invalid key? This is my .env:\n\nOPENAI_API_KEY="
        + secrets["openai"]
        + "\nDATABASE_URL=postgres://shop:"
        + secrets["pg_password"]
        + "@db.example.com:5432/shop",
        "Invalid API key error",
    )
    leaked = new(
        "chatgpt",
        "Can you check this AWS config? aws_access_key_id = " + secrets["aws_id"] + "\naws_secret_access_key = " + secrets["aws_secret"],
        "AWS config check",
    )
    leaked["shared"] = True
    new(
        "chatgpt",
        'Stripe keeps failing with this:\n\nstripe.api_key = "' + secrets["stripe"] + '"\nInvalidRequestError: No such customer',
        "Stripe customer error",
    )
    new(
        "chatgpt",
        "I can't log in to the client's WordPress, my password is "
        + secrets["password"]
        + " and it says wrong credentials. What can I check?",
        "WordPress login problem",
    )
    new(
        "claude",
        "Fill this invoice for me: Sam Rivera, RUT 12.345.678-5, phone +56 9 8765 4321, sam.rivera@example.com, "
        "card 4111 1111 1111 1111 exp 09/29",
        "Invoice details",
    )
    new("gemini", "Write a commit message for this diff, token is " + secrets["github"], "Commit message")
    for conv in convs:
        if conv.get("model_hint"):
            conv["model"] = conv["model_hint"]
            continue
        conv["model"] = {
            "chatgpt": rng.choice(["gpt-6-2-sol", "gpt-6-2-sol", "gpt-6-3-astra-thinking", "gpt-5-6-terra"]),
            "claude": None,
            "gemini": None,
        }[conv["app"]]
    convs.sort(key=lambda c: c["start"])
    return convs


# ---------------------------------------------------------------------------
# writers for each format


def _chatgpt(conv: dict, rng: random.Random) -> dict:
    conv_id = str(uuid.UUID(int=rng.getrandbits(128)))
    mapping, parent = {}, "client-created-root"
    mapping[parent] = {"id": parent, "message": None, "parent": None, "children": []}
    when = conv["start"]

    def add(role: str, content: dict, meta: dict | None = None) -> None:
        nonlocal parent, when
        node_id = str(uuid.UUID(int=rng.getrandbits(128)))
        when += timedelta(seconds=rng.randint(20, 400))
        mapping[node_id] = {
            "id": node_id,
            "parent": parent,
            "children": [],
            "message": {
                "id": node_id,
                "author": {"role": role, "name": None, "metadata": {}},
                "create_time": when.timestamp(),
                "update_time": None,
                "content": content,
                "status": "finished_successfully",
                "end_turn": role == "assistant",
                "weight": 1.0,
                "metadata": meta or {},
                "recipient": "all",
            },
        }
        mapping[parent]["children"].append(node_id)
        parent = node_id

    add("system", {"content_type": "text", "parts": [""]}, {"is_visually_hidden_from_conversation": True})
    add(
        "user",
        {
            "content_type": "user_editable_context",
            "user_profile": "I'm Sam, a freelance marketer in Santiago.",
            "user_instructions": "Be concise. Use metric units.",
        },
        {"is_visually_hidden_from_conversation": True},
    )
    for role, text in conv["turns"]:
        if role == "assistant" and "thinking" in (conv["model"] or ""):
            add(
                "assistant",
                {"content_type": "thoughts", "thoughts": [{"summary": "Planning", "content": _reply(rng, 4, 10)}]},
                {"model_slug": conv["model"]},
            )
        meta = {"model_slug": conv["model"]} if role == "assistant" else {}
        add(role, {"content_type": "text", "parts": [text]}, meta)
    return {
        "title": conv["title"],
        "create_time": conv["start"].timestamp(),
        "update_time": when.timestamp(),
        "mapping": mapping,
        "current_node": parent,
        "conversation_id": conv_id,
        "id": conv_id,
        "default_model_slug": conv["model"],
        "is_archived": False,
    }


def _claude(conv: dict, rng: random.Random) -> dict:
    conv_id = str(uuid.UUID(int=rng.getrandbits(128)))
    msgs, parent, when = [], "00000000-0000-4000-8000-000000000000", conv["start"]
    for role, text in conv["turns"]:
        msg_id = str(uuid.UUID(int=rng.getrandbits(128)))
        when += timedelta(seconds=rng.randint(20, 400))
        stamp = when.isoformat()
        content = [{"type": "text", "text": text, "citations": []}]
        if role == "assistant":
            content.insert(0, {"type": "thinking", "thinking": _reply(rng, 2, 6), "summaries": []})
        else:
            content.insert(
                0, {"type": "injected_prompt_block", "prompt": "Today is " + when.date().isoformat(), "injection_source": "date_note"}
            )
        msgs.append(
            {
                "uuid": msg_id,
                "text": text,
                "content": content,
                "sender": "human" if role == "user" else "assistant",
                "created_at": stamp,
                "updated_at": stamp,
                "attachments": [],
                "files": [],
                "parent_message_uuid": parent,
            }
        )
        parent = msg_id
    return {
        "uuid": conv_id,
        "name": conv["title"],
        "summary": "",
        "created_at": conv["start"].isoformat(),
        "updated_at": when.isoformat(),
        "account": {"uuid": "acct"},
        "chat_messages": msgs,
    }


def _gemini_records(conv: dict) -> list[dict]:
    records = []
    turns = conv["turns"]
    for i in range(0, len(turns) - 1, 2):
        prompt, answer = turns[i][1], turns[i + 1][1]
        when = conv["start"] + timedelta(minutes=i)
        records.append(
            {
                "header": "Gemini Apps",
                "title": "Prompted " + prompt,
                "time": when.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "products": ["Gemini Apps"],
                "activityControls": ["Gemini Apps Activity"],
                "safeHtmlItem": [{"html": "<p>" + answer.replace("&", "&amp;").replace("<", "&lt;") + "</p>"}],
            }
        )
    return records


def _gemini_html(records: list[dict]) -> str:
    cells = []
    for r in records:
        when = datetime.strptime(r["time"], "%Y-%m-%dT%H:%M:%S.000Z")
        hour = when.hour % 12 or 12
        stamp = f"{when:%b} {when.day}, {when.year}, {hour}:{when:%M:%S}\u202f{when:%p} UTC"
        prompt = r["title"][len("Prompted ") :].replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
        cells.append(
            '<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp"><div class="mdl-grid">'
            '<div class="header-cell mdl-cell mdl-cell--12-col"><p class="mdl-typography--title">Gemini Apps<br></p></div>'
            '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">Prompted\u00a0'
            + prompt
            + "<br>"
            + stamp
            + "<br>"
            + r["safeHtmlItem"][0]["html"]
            + "</div>"
            '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1 mdl-typography--text-right"></div>'
            "</div></div>"
        )
    return (
        '<html lang="en"><head><meta charset="utf-8"><title>My Activity</title></head><body>'
        '<div class="mdl-grid">' + "".join(cells) + "</div></body></html>"
    )


def _claude_code_session(rng: random.Random, prompts: list[str], day: datetime) -> str:
    session = str(uuid.UUID(int=rng.getrandbits(128)))
    lines, when = [], day
    for prompt in prompts:
        when += timedelta(minutes=rng.randint(2, 30))
        lines.append(
            {
                "type": "user",
                "sessionId": session,
                "cwd": "/home/sam/shop",
                "timestamp": when.isoformat(),
                "message": {"role": "user", "content": prompt},
            }
        )
        when += timedelta(seconds=40)
        lines.append(
            {
                "type": "assistant",
                "sessionId": session,
                "timestamp": when.isoformat(),
                "message": {
                    "role": "assistant",
                    "model": "claude-sonnet-5-6",
                    "content": [{"type": "text", "text": _reply(rng, 2, 5)}],
                    "usage": {
                        "input_tokens": rng.randint(800, 4000),
                        "output_tokens": rng.randint(200, 900),
                        "cache_read_input_tokens": rng.randint(5000, 40000),
                    },
                },
            }
        )
        lines.append(
            {
                "type": "user",
                "sessionId": session,
                "timestamp": when.isoformat(),
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]},
            }
        )
    return "\n".join(json.dumps(line) for line in lines) + "\n"


def _codex_session(rng: random.Random, prompts: list[str], day: datetime) -> str:
    session = str(uuid.UUID(int=rng.getrandbits(128)))
    lines = [
        {"timestamp": day.isoformat(), "type": "session_meta", "payload": {"id": session, "cwd": "/home/sam/blog"}},
        {"timestamp": day.isoformat(), "type": "turn_context", "payload": {"model": "gpt-6-2-sol", "cwd": "/home/sam/blog"}},
        {
            "timestamp": day.isoformat(),
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "<environment_context>cwd=/home/sam/blog</environment_context>"},
        },
    ]
    when = day
    for prompt in prompts:
        when += timedelta(minutes=rng.randint(2, 30))
        lines.append({"timestamp": when.isoformat(), "type": "event_msg", "payload": {"type": "user_message", "message": prompt}})
        lines.append(
            {"timestamp": when.isoformat(), "type": "event_msg", "payload": {"type": "agent_message", "message": _reply(rng, 2, 4)}}
        )
        lines.append(
            {
                "timestamp": when.isoformat(),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {
                            "input_tokens": rng.randint(9000, 60000),
                            "cached_input_tokens": rng.randint(5000, 9000),
                            "output_tokens": rng.randint(300, 2000),
                            "reasoning_output_tokens": 120,
                            "total_tokens": 0,
                        }
                    },
                },
            }
        )
    return "\n".join(json.dumps(line) for line in lines) + "\n"


def build(dest: Path, seed: int = 7) -> dict[str, Path]:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed + 1)
    convs = plan(seed)

    pairs = [(c, _chatgpt(c, rng)) for c in convs if c["app"] == "chatgpt"]
    chatgpt = [exported for _, exported in pairs]
    shares = [
        {
            "id": str(uuid.UUID(int=rng.getrandbits(128))),
            "conversation_id": exported["conversation_id"],
            "title": exported["title"],
            "is_anonymous": True,
        }
        for conv, exported in pairs
        if conv.get("shared") or exported is chatgpt[3]
    ]
    zip_path = dest / "chatgpt-export.zip"
    folder = "8c1f0a2e9b7d-2026-12-20-14-03-11"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for i in range(0, len(chatgpt), 100):
            archive.writestr(f"{folder}/conversations-{i // 100:03d}.json", json.dumps(chatgpt[i : i + 100]))
        archive.writestr(f"{folder}/shared_conversations.json", json.dumps(shares))
        archive.writestr(f"{folder}/user.json", json.dumps({"id": "user-demo", "chatgpt_plus_user": True}))

    claude_dir = dest / "claude-export"
    claude_dir.mkdir(exist_ok=True)
    claude = [_claude(c, rng) for c in convs if c["app"] == "claude"]
    (claude_dir / "conversations.json").write_text(json.dumps(claude), encoding="utf-8")
    (claude_dir / "users.json").write_text(json.dumps([{"uuid": "acct", "full_name": "Sam"}]), encoding="utf-8")

    gemini_dir = dest / "takeout" / "My Activity" / "Gemini Apps"
    gemini_dir.mkdir(parents=True, exist_ok=True)
    records = [r for c in convs if c["app"] == "gemini" for r in _gemini_records(c)]
    records.append({"header": "Gemini Apps", "title": "Used Gemini Apps", "time": "2026-11-02T10:00:00.000Z"})
    records.sort(key=lambda r: r["time"], reverse=True)
    (gemini_dir / "MyActivity.json").write_text(json.dumps(records), encoding="utf-8")
    (gemini_dir / "MyActivity.html").write_text(_gemini_html([r for r in records if "safeHtmlItem" in r]), encoding="utf-8")

    cc_dir = dest / "claude-code" / "projects" / "-home-sam-shop"
    cc_dir.mkdir(parents=True, exist_ok=True)
    codex_dir = dest / "codex" / "sessions" / "2026" / "11"
    codex_dir.mkdir(parents=True, exist_ok=True)
    for i in range(8):
        day = START + timedelta(days=20 * i)
        prompts = (
            ["run the tests and fix whatever fails", "add a loading state to the checkout button", "Run the tests and fix whatever fails"]
            if i % 2 == 0
            else ["review my last commit for bugs", "run the tests and fix whatever fails"]
        )
        (cc_dir / f"session-{i}.jsonl").write_text(_claude_code_session(rng, prompts, day), encoding="utf-8")
        (codex_dir / f"rollout-2026-11-{i + 1:02d}T10-00-00-{i}.jsonl").write_text(
            _codex_session(rng, ["write a commit message for my staged changes", "review my last commit for bugs"], day), encoding="utf-8"
        )
    return {
        "chatgpt": zip_path,
        "claude": claude_dir / "conversations.json",
        "gemini": gemini_dir,
        "claude_code": dest / "claude-code",
        "codex": dest / "codex",
    }


if __name__ == "__main__":
    out = build(Path(sys.argv[1] if len(sys.argv) > 1 else "demo-exports"))
    for key, value in out.items():
        print(f"{key:12} {value}")
