"""Read chat history exported from ChatGPT, Claude and Gemini, and local Claude Code and Codex logs.

Everything here is standard library only. Each reader turns one export into a list of
:class:`Conversation` objects with plain-text :class:`Message` items, so the rest of the
package never has to know which app the history came from.

Supported inputs (a file, a folder or the .zip the app emails you):

* ChatGPT: ``conversations.json`` or the sharded ``conversations-000.json`` files, plus
  ``shared_conversations.json`` for chats you shared by link.
* Claude: ``conversations.json`` from Settings > Privacy > Export data.
* Gemini: Google Takeout ``My Activity/Gemini Apps/MyActivity.json`` or ``MyActivity.html``.
* Claude Code: ``~/.claude/projects/<project>/<session>.jsonl``.
* Codex: ``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl``.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

SOURCES = ("chatgpt", "claude", "gemini", "claude-code", "codex")


@dataclass
class Message:
    """One turn. ``kind`` is ``text`` for what people read, or ``attachment``, ``reasoning``,
    ``tool`` or ``instructions`` for the hidden parts that still cost tokens or can leak data."""

    role: str
    text: str
    time: datetime | None = None
    model: str | None = None
    kind: str = "text"
    usage: dict | None = None


@dataclass
class Conversation:
    source: str
    id: str
    title: str
    messages: list[Message] = field(default_factory=list)
    created: datetime | None = None
    url: str | None = None
    shared: bool = False
    share_url: str | None = None
    origin: str = ""

    @property
    def user_messages(self) -> list[Message]:
        return [m for m in self.messages if m.role == "user" and m.kind == "text" and m.text.strip()]


@dataclass
class LoadResult:
    conversations: list[Conversation] = field(default_factory=list)
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# helpers


def _utc(value) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        if value > 1e12:  # milliseconds
            value = value / 1000
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


class _TextFromHTML(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCK and tag != "li":
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextFromHTML()
    parser.feed(markup or "")
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\u00a0]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def estimate_tokens(text: str) -> int:
    """Rough token count without a tokenizer: about four characters per token for
    Latin scripts and one token per character for Chinese, Japanese and Korean."""
    if not text:
        return 0
    wide = sum(1 for ch in text if "\u3040" <= ch <= "\u30ff" or "\u3400" <= ch <= "\u9fff" or "\uac00" <= ch <= "\ud7af")
    return max(1, round(wide + (len(text) - wide) / 4))


# ---------------------------------------------------------------------------
# ChatGPT


def _chatgpt_text(content: dict) -> tuple[str, str]:
    ctype = content.get("content_type")
    if ctype in ("text", "multimodal_text"):
        parts = []
        for part in content.get("parts") or []:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "text", "\n".join(p for p in parts if p)
    if ctype == "code":
        return "tool", content.get("text") or ""
    if ctype in ("execution_output", "tether_quote", "tether_browsing_display", "system_error"):
        return "tool", content.get("text") or content.get("result") or ""
    if ctype == "thoughts":
        chunks = [t.get("content") or t.get("summary") or "" for t in content.get("thoughts") or [] if isinstance(t, dict)]
        return "reasoning", "\n".join(chunks)
    if ctype == "reasoning_recap":
        return "reasoning", content.get("content") or ""
    if ctype == "user_editable_context":
        fields = [content.get("user_profile") or "", content.get("user_instructions") or ""]
        return "instructions", "\n".join(f for f in fields if f)
    return "other", content.get("text") or ""


def parse_chatgpt(data: list, origin: str = "") -> list[Conversation]:
    conversations = []
    for conv in data:
        if not isinstance(conv, dict) or "mapping" not in conv:
            continue
        mapping = conv.get("mapping") or {}
        node_id = conv.get("current_node")
        chain = []
        seen = set()
        while node_id and node_id in mapping and node_id not in seen:
            seen.add(node_id)
            chain.append(mapping[node_id])
            node_id = mapping[node_id].get("parent")
        if not chain:  # no current_node: fall back to every message in time order
            chain = [n for n in mapping.values() if n.get("message")]
            chain.sort(key=lambda n: n["message"].get("create_time") or 0, reverse=True)
        conv_id = conv.get("conversation_id") or conv.get("id") or ""
        out = Conversation(
            source="chatgpt",
            id=conv_id,
            title=(conv.get("title") or "").strip() or "Untitled",
            created=_utc(conv.get("create_time")),
            url=f"https://chatgpt.com/c/{conv_id}" if conv_id else None,
            origin=origin,
        )
        default_model = conv.get("default_model_slug")
        for node in reversed(chain):
            msg = node.get("message")
            if not msg:
                continue
            meta = msg.get("metadata") or {}
            role = (msg.get("author") or {}).get("role") or "unknown"
            kind, text = _chatgpt_text(msg.get("content") or {})
            if kind == "other" or not text.strip():
                continue
            if meta.get("is_visually_hidden_from_conversation") and kind == "text":
                continue
            if role == "tool":
                kind = "tool"
            if kind == "instructions":
                role = "system"
            out.messages.append(
                Message(
                    role=role,
                    text=text,
                    time=_utc(msg.get("create_time")),
                    model=meta.get("model_slug") or (default_model if role == "assistant" else None),
                    kind=kind,
                )
            )
        conversations.append(out)
    return conversations


def apply_chatgpt_shares(conversations: list[Conversation], shares: list) -> None:
    by_id = {c.id: c for c in conversations if c.source == "chatgpt"}
    for share in shares or []:
        if not isinstance(share, dict):
            continue
        conv = by_id.get(share.get("conversation_id"))
        if conv is not None:
            conv.shared = True
            if share.get("id"):
                conv.share_url = f"https://chatgpt.com/share/{share['id']}"


# ---------------------------------------------------------------------------
# Claude

_CLAUDE_ROOT = "00000000-0000-4000-8000-000000000000"


def _claude_blocks(msg: dict) -> list[tuple[str, str]]:
    blocks = []
    for block in msg.get("content") or []:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype in ("text", "voice_note"):
            blocks.append(("text", block.get("text") or ""))
        elif btype == "thinking":
            blocks.append(("reasoning", block.get("thinking") or ""))
        elif btype == "tool_use":
            payload = block.get("input")
            blocks.append(("tool", json.dumps(payload, ensure_ascii=False) if payload else ""))
        elif btype == "tool_result":
            items = block.get("content") or []
            texts = [i.get("text") or "" for i in items if isinstance(i, dict)]
            blocks.append(("tool", "\n".join(texts)))
    if not any(kind == "text" and text.strip() for kind, text in blocks) and (msg.get("text") or "").strip():
        blocks.insert(0, ("text", msg["text"]))
    return [(k, t) for k, t in blocks if t.strip()]


def _claude_chain(messages: list[dict]) -> list[dict]:
    if not any(m.get("parent_message_uuid") for m in messages):
        return sorted(messages, key=lambda m: m.get("created_at") or "") if all(m.get("created_at") for m in messages) else messages
    by_id = {m.get("uuid"): m for m in messages}
    parents = {m.get("parent_message_uuid") for m in messages}
    leaves = [m for m in messages if m.get("uuid") not in parents]
    leaf = max(leaves or messages, key=lambda m: m.get("created_at") or "")
    chain, seen = [], set()
    node = leaf
    while node is not None and node.get("uuid") not in seen:
        seen.add(node.get("uuid"))
        chain.append(node)
        parent = node.get("parent_message_uuid")
        node = by_id.get(parent) if parent and parent != _CLAUDE_ROOT else None
    return list(reversed(chain))


def parse_claude(data: list, origin: str = "") -> list[Conversation]:
    conversations = []
    for conv in data:
        if not isinstance(conv, dict):
            continue
        raw = conv.get("chat_messages")
        if raw is None:
            raw = conv.get("messages")
        if raw is None:
            continue
        conv_id = conv.get("uuid") or ""
        out = Conversation(
            source="claude",
            id=conv_id,
            title=(conv.get("name") or "").strip(),
            created=_utc(conv.get("created_at")),
            url=f"https://claude.ai/chat/{conv_id}" if conv_id else None,
            origin=origin,
        )
        for msg in _claude_chain([m for m in raw if isinstance(m, dict)]):
            sender = msg.get("sender") or msg.get("role") or ""
            role = "user" if sender in ("human", "user") else "assistant" if sender == "assistant" else sender
            when = _utc(msg.get("created_at"))
            model = msg.get("model") or conv.get("model")
            for kind, text in _claude_blocks(msg):
                out.messages.append(Message(role=role, text=text, time=when, model=model, kind=kind))
            for attachment in msg.get("attachments") or []:
                extracted = (attachment or {}).get("extracted_content") or ""
                if extracted.strip():
                    out.messages.append(Message(role=role, text=extracted, time=when, kind="attachment"))
        if not out.title:
            first = next((m.text for m in out.messages if m.role == "user" and m.kind == "text"), "")
            out.title = first.strip().splitlines()[0][:60] if first.strip() else "Untitled"
        conversations.append(out)
    return conversations


# ---------------------------------------------------------------------------
# Gemini (Google Takeout)

_PROMPTED = re.compile(r"^Prompted[\s\u00a0]+", re.S)


def parse_gemini_json(data: list, origin: str = "") -> tuple[list[Conversation], int]:
    conversations, skipped = [], 0
    for index, record in enumerate(data):
        if not isinstance(record, dict):
            continue
        header = (record.get("header") or "").lower()
        if header and "gemini" not in header and "bard" not in header:
            continue
        title = record.get("title") or ""
        if not _PROMPTED.match(title):
            skipped += 1
            continue
        prompt = _PROMPTED.sub("", title, count=1).strip()
        when = _utc(record.get("time"))
        answer = "\n".join(html_to_text(item.get("html") or "") for item in record.get("safeHtmlItem") or [] if isinstance(item, dict))
        conv = Conversation(
            source="gemini",
            id=f"{record.get('time') or ''}#{index}",
            title=prompt.splitlines()[0][:60] if prompt else "Untitled",
            created=when,
            origin=origin,
        )
        conv.messages.append(Message(role="user", text=prompt, time=when))
        if answer.strip():
            conv.messages.append(Message(role="assistant", text=answer, time=when))
        conversations.append(conv)
    return conversations, skipped


_GEMINI_STAMP = re.compile(
    r"^[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2}:\d{2}[\s\u202f\u00a0]?[AP]M(?:\s+[A-Za-z]{2,5}|\s+GMT[+-]\d{1,2}(?::\d{2})?)?$"
)


class _GeminiHTML(HTMLParser):
    """Collect the Gemini Apps cells of a Takeout My Activity page as lists of lines."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cells: list[tuple[str, list[str]]] = []
        self._depth = 0
        self._cell_depth = None
        self._header: list[str] = []
        self._body: list[str] = []
        self._in = None  # "header" | "body"
        self._in_depth = None

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            self._depth += 1
            classes = (dict(attrs).get("class") or "").split()
            if "outer-cell" in classes:
                self._cell_depth = self._depth
                self._header, self._body = [], []
            elif self._cell_depth is not None and self._in is None:
                if "header-cell" in classes:
                    self._in, self._in_depth = "header", self._depth
                elif "content-cell" in classes and "mdl-typography--body-1" in classes and not self._body:
                    self._in, self._in_depth = "body", self._depth
        elif tag == "br" and self._in == "body":
            self._body.append("\n")
        elif tag in ("p", "li") and self._in == "body":
            self._body.append("\n")

    def handle_endtag(self, tag):
        if tag != "div":
            return
        if self._in is not None and self._depth == self._in_depth:
            self._in = None
        if self._cell_depth is not None and self._depth == self._cell_depth:
            lines = [line.strip() for line in "".join(self._body).split("\n")]
            self.cells.append(("".join(self._header).strip(), [line for line in lines if line]))
            self._cell_depth = None
        self._depth -= 1

    def handle_data(self, data):
        if self._in == "header":
            self._header.append(data)
        elif self._in == "body":
            self._body.append(data)


def _gemini_stamp(text: str) -> datetime | None:
    clean = re.sub(r"[\u202f\u00a0]", " ", text)
    match = re.match(r"^(\w{3} \d{1,2}, \d{4}, \d{1,2}:\d{2}:\d{2} [AP]M)", clean)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%b %d, %Y, %I:%M:%S %p").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_gemini_html(markup: str, origin: str = "") -> tuple[list[Conversation], int]:
    parser = _GeminiHTML()
    parser.feed(markup)
    conversations, skipped = [], 0
    for index, (header, lines) in enumerate(parser.cells):
        if "gemini" not in header.lower() and "bard" not in header.lower():
            continue
        if not lines or not _PROMPTED.match(lines[0]):
            skipped += 1
            continue
        stamp = next((i for i, line in enumerate(lines[1:], 1) if _GEMINI_STAMP.match(re.sub(r"[\u202f\u00a0]", " ", line))), None)
        if stamp is None:
            skipped += 1
            continue
        prompt = "\n".join([_PROMPTED.sub("", lines[0], count=1), *lines[1:stamp]]).strip()
        answer = "\n".join(lines[stamp + 1 :]).strip()
        when = _gemini_stamp(lines[stamp])
        conv = Conversation(source="gemini", id=f"{lines[stamp]}#{index}", title=prompt.splitlines()[0][:60], created=when, origin=origin)
        conv.messages.append(Message(role="user", text=prompt, time=when))
        if answer:
            conv.messages.append(Message(role="assistant", text=answer, time=when))
        conversations.append(conv)
    return conversations, skipped


# ---------------------------------------------------------------------------
# Claude Code and Codex logs (JSON Lines)

_CC_NOISE = ("<command-name>", "<local-command-stdout>", "<command-message>", "Caveat: The messages below")


def parse_claude_code(lines: Iterable[str], origin: str = "") -> Conversation | None:
    conv = None
    for raw in lines:
        try:
            record = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(record, dict) or record.get("type") not in ("user", "assistant"):
            continue
        message = record.get("message") or {}
        if conv is None:
            session = record.get("sessionId") or Path(origin).stem
            conv = Conversation(source="claude-code", id=session, title="", created=_utc(record.get("timestamp")), origin=origin)
        role = message.get("role") or record["type"]
        when = _utc(record.get("timestamp"))
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        usage = message.get("usage") if role == "assistant" else None
        for block in blocks:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text":
                text = block.get("text") or ""
                if role == "user" and (record.get("isMeta") or text.lstrip().startswith(_CC_NOISE)):
                    continue
                kind = "text"
            elif btype == "thinking":
                text, kind = block.get("thinking") or "", "reasoning"
            elif btype == "tool_use":
                text, kind = json.dumps(block.get("input") or {}, ensure_ascii=False), "tool"
            elif btype == "tool_result":
                inner = block.get("content")
                text = inner if isinstance(inner, str) else "\n".join(i.get("text") or "" for i in inner or [] if isinstance(i, dict))
                kind = "tool"
            else:
                continue
            if text.strip():
                conv.messages.append(Message(role=role, text=text, time=when, model=message.get("model"), kind=kind, usage=usage))
                usage = None  # count a message's usage once
    if conv is not None:
        first = next((m.text for m in conv.messages if m.role == "user" and m.kind == "text"), "")
        conv.title = first.strip().splitlines()[0][:60] if first.strip() else "Untitled"
    return conv


_CODEX_NOISE = ("<environment_context>", "<user_instructions>", "<permissions instructions>", "# AGENTS.md instructions")


def parse_codex(lines: Iterable[str], origin: str = "") -> Conversation | None:
    conv = None
    model = None
    for raw in lines:
        try:
            record = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        rtype, payload = record.get("type"), record.get("payload") or {}
        when = _utc(record.get("timestamp"))
        if conv is None:
            conv = Conversation(source="codex", id=Path(origin).stem, title="", created=when, origin=origin)
        if rtype == "session_meta":
            conv.id = payload.get("id") or conv.id
        elif rtype == "turn_context":
            model = payload.get("model") or model
        elif rtype == "event_msg":
            ptype = payload.get("type")
            if ptype == "user_message":
                text = payload.get("message") or ""
                if text.strip() and not text.lstrip().startswith(_CODEX_NOISE):
                    conv.messages.append(Message(role="user", text=text, time=when))
            elif ptype == "agent_message":
                text = payload.get("message") or ""
                if text.strip():
                    conv.messages.append(Message(role="assistant", text=text, time=when, model=model))
            elif ptype == "token_count":
                info = payload.get("info") or {}
                last = info.get("last_token_usage")
                if last:
                    conv.messages.append(Message(role="assistant", text="", time=when, model=model, kind="usage", usage=last))
    if conv is not None:
        first = next((m.text for m in conv.messages if m.role == "user"), "")
        conv.title = first.strip().splitlines()[0][:60] if first.strip() else "Untitled"
    return conv


# ---------------------------------------------------------------------------
# detection and loading


def _sniff_json(data) -> str | None:
    if isinstance(data, list):
        for item in data[:20]:
            if not isinstance(item, dict):
                continue
            if "mapping" in item:
                return "chatgpt"
            if "chat_messages" in item or ("uuid" in item and "messages" in item):
                return "claude"
            if "conversation_id" in item and "mapping" not in item and "is_anonymous" in item:
                return "chatgpt-shares"
            if "title" in item and ("header" in item or "safeHtmlItem" in item):
                return "gemini"
        return None
    return None


def _sniff_jsonl(first_lines: list[str]) -> str | None:
    for raw in first_lines:
        try:
            record = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        if record.get("type") in ("session_meta", "turn_context", "response_item", "event_msg") and "payload" in record:
            return "codex"
        if record.get("type") in ("user", "assistant", "summary", "system") and ("message" in record or "sessionId" in record):
            return "claude-code"
    return None


def _load_json_text(text: str, name: str, result: LoadResult, shares: list) -> None:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        result.warnings.append(f"{name}: not valid JSON, skipped")
        return
    kind = _sniff_json(data)
    if kind == "chatgpt":
        result.conversations.extend(parse_chatgpt(data, name))
    elif kind == "claude":
        result.conversations.extend(parse_claude(data, name))
    elif kind == "chatgpt-shares":
        shares.extend(data)
    elif kind == "gemini":
        convs, skipped = parse_gemini_json(data, name)
        result.conversations.extend(convs)
        result.skipped += skipped


def _load_jsonl_text(text: str, name: str, result: LoadResult) -> None:
    lines = text.splitlines()
    kind = _sniff_jsonl(lines[:30])
    conv = parse_codex(lines, name) if kind == "codex" else parse_claude_code(lines, name) if kind == "claude-code" else None
    if conv is not None and conv.messages:
        result.conversations.append(conv)


_WANTED_JSON = re.compile(r"(^|/)(conversations(-\d+)?|shared_conversations|myactivity|MyActivity)\.json$", re.I)


def _is_wanted_json(name: str) -> bool:
    return bool(_WANTED_JSON.search(name.replace("\\", "/")))


def _is_gemini_html(name: str) -> bool:
    return name.replace("\\", "/").lower().endswith("myactivity.html")


def _iter_files(path: Path) -> Iterator[Path]:
    if path.is_dir():
        for child in sorted(path.rglob("*")):
            if child.is_file():
                yield child
    else:
        yield path


def load(paths: Iterable[str | Path], sources: Iterable[str] | None = None) -> LoadResult:
    """Load every supported export found in ``paths`` (files, folders or .zip archives)."""
    result = LoadResult()
    shares: list = []
    for raw in paths:
        root = Path(raw).expanduser()
        if not root.exists():
            result.warnings.append(f"{raw}: not found")
            continue
        for path in _iter_files(root):
            name = str(path)
            lower = name.lower()
            if lower.endswith(".zip"):
                _load_zip(path, result, shares)
            elif lower.endswith(".jsonl"):
                _load_jsonl_text(path.read_text(encoding="utf-8", errors="replace"), name, result)
            elif lower.endswith(".json") and (_is_wanted_json(name) or not root.is_dir()):
                _load_json_text(path.read_text(encoding="utf-8", errors="replace"), name, result, shares)
            elif _is_gemini_html(name):
                convs, skipped = parse_gemini_html(path.read_text(encoding="utf-8", errors="replace"), name)
                result.conversations.extend(convs)
                result.skipped += skipped
    apply_chatgpt_shares(result.conversations, shares)
    result.conversations = _dedupe_gemini(result.conversations)
    if sources:
        wanted = set(sources)
        result.conversations = [c for c in result.conversations if c.source in wanted]
    return result


def _dedupe_gemini(conversations: list[Conversation]) -> list[Conversation]:
    """Takeout can hold the same activity as both MyActivity.json and MyActivity.html."""
    seen, out = set(), []
    for conv in conversations:
        if conv.source == "gemini":
            first = conv.messages[0].text.strip() if conv.messages else ""
            minute = conv.created.strftime("%Y%m%d%H%M") if conv.created else ""
            key = (first, minute)
            if key in seen:
                continue
            seen.add(key)
        out.append(conv)
    return out


def _load_zip(path: Path, result: LoadResult, shares: list) -> None:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        result.warnings.append(f"{path}: not a valid zip, skipped")
        return
    with archive:
        for info in sorted(archive.infolist(), key=lambda i: i.filename):
            if info.is_dir():
                continue
            member = info.filename
            label = f"{path}!{member}"
            lower = member.lower()
            if _is_wanted_json(member):
                _load_json_text(archive.read(info).decode("utf-8", errors="replace"), label, result, shares)
            elif lower.endswith(".jsonl"):
                _load_jsonl_text(archive.read(info).decode("utf-8", errors="replace"), label, result)
            elif _is_gemini_html(member):
                convs, skipped = parse_gemini_html(archive.read(info).decode("utf-8", errors="replace"), label)
                result.conversations.extend(convs)
                result.skipped += skipped
            elif lower.endswith(".zip"):
                nested = io.BytesIO(archive.read(info))
                _load_zip(nested, result, shares)  # type: ignore[arg-type]


def default_local_paths() -> list[Path]:
    """Where Claude Code and Codex keep their logs on this machine, if they exist."""
    home = Path.home()
    return [p for p in (home / ".claude" / "projects", home / ".codex" / "sessions") if p.exists()]


__all__ = [
    "Conversation",
    "LoadResult",
    "Message",
    "SOURCES",
    "default_local_paths",
    "estimate_tokens",
    "html_to_text",
    "load",
    "parse_chatgpt",
    "parse_claude",
    "parse_claude_code",
    "parse_codex",
    "parse_gemini_html",
    "parse_gemini_json",
]
