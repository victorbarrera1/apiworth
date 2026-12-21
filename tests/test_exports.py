import io
import json
import zipfile

import pytest

from apiworth import exports


def chatgpt_conversation(conv_id="c1", current="n3", extra_branch=True):
    def node(nid, parent, role, content, meta=None, t=1.0):
        return {
            "id": nid,
            "parent": parent,
            "children": [],
            "message": {"author": {"role": role}, "create_time": 1798000000 + t, "content": content, "metadata": meta or {}},
        }

    mapping = {
        "root": {"id": "root", "parent": None, "children": ["n0"], "message": None},
        "n0": node("n0", "root", "system", {"content_type": "text", "parts": [""]}, {"is_visually_hidden_from_conversation": True}),
        "ctx": node(
            "ctx",
            "n0",
            "user",
            {"content_type": "user_editable_context", "user_profile": "I live in Lima", "user_instructions": "Be brief"},
            {"is_visually_hidden_from_conversation": True},
        ),
        "n1": node("n1", "ctx", "user", {"content_type": "text", "parts": ["Translate this: hola"]}, t=2),
        "n2": node(
            "n2",
            "n1",
            "assistant",
            {"content_type": "thoughts", "thoughts": [{"summary": "s", "content": "thinking"}]},
            {"model_slug": "gpt-6-2-sol"},
            t=3,
        ),
        "n3": node("n3", "n2", "assistant", {"content_type": "text", "parts": ["hello"]}, {"model_slug": "gpt-6-2-sol"}, t=4),
    }
    if extra_branch:
        mapping["old"] = node("old", "n1", "assistant", {"content_type": "text", "parts": ["an older regenerated answer"]})
    return {
        "title": "Translate",
        "create_time": 1798000000,
        "mapping": mapping,
        "current_node": current,
        "conversation_id": conv_id,
        "default_model_slug": "gpt-6-2-sol",
    }


def test_chatgpt_follows_current_branch_and_keeps_hidden_parts():
    [conv] = exports.parse_chatgpt([chatgpt_conversation()])
    assert conv.source == "chatgpt"
    assert conv.url == "https://chatgpt.com/c/c1"
    kinds = [(m.role, m.kind, m.text) for m in conv.messages]
    assert ("system", "instructions", "I live in Lima\nBe brief") in kinds
    assert ("assistant", "reasoning", "thinking") in kinds
    assert ("assistant", "text", "hello") in kinds
    assert all("older regenerated" not in m.text for m in conv.messages)
    assert conv.messages[-1].model == "gpt-6-2-sol"
    assert [m.text for m in conv.user_messages] == ["Translate this: hola"]


def test_chatgpt_zip_with_shards_and_shared_links(tmp_path):
    path = tmp_path / "export.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("abc-2026/conversations-000.json", json.dumps([chatgpt_conversation("a")]))
        archive.writestr("abc-2026/conversations-001.json", json.dumps([chatgpt_conversation("b")]))
        archive.writestr(
            "abc-2026/shared_conversations.json", json.dumps([{"id": "s1", "conversation_id": "b", "title": "x", "is_anonymous": True}])
        )
        archive.writestr("abc-2026/user.json", json.dumps({"id": "u"}))
    result = exports.load([path])
    assert sorted(c.id for c in result.conversations) == ["a", "b"]
    shared = [c for c in result.conversations if c.shared]
    assert [c.share_url for c in shared] == ["https://chatgpt.com/share/s1"]


def claude_conversation():
    root = "00000000-0000-4000-8000-000000000000"
    return {
        "uuid": "u1",
        "name": "",
        "created_at": "2026-11-02T10:00:00.000000+00:00",
        "chat_messages": [
            {
                "uuid": "m1",
                "sender": "human",
                "created_at": "2026-11-02T10:00:00+00:00",
                "parent_message_uuid": root,
                "text": "",
                "content": [{"type": "injected_prompt_block", "prompt": "date note"}, {"type": "text", "text": "Fix my SQL"}],
                "attachments": [{"file_name": "q.sql", "extracted_content": "select * from t"}],
            },
            {
                "uuid": "m2",
                "sender": "assistant",
                "created_at": "2026-11-02T10:01:00+00:00",
                "parent_message_uuid": "m1",
                "text": "first try",
                "content": [{"type": "text", "text": "first try"}],
            },
            {
                "uuid": "m3",
                "sender": "assistant",
                "created_at": "2026-11-02T10:02:00+00:00",
                "parent_message_uuid": "m1",
                "text": "",
                "content": [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "second try"}],
            },
        ],
    }


def test_claude_takes_latest_branch_and_skips_injected_blocks():
    [conv] = exports.parse_claude([claude_conversation()])
    texts = [(m.role, m.kind, m.text) for m in conv.messages]
    assert ("user", "text", "Fix my SQL") in texts
    assert ("user", "attachment", "select * from t") in texts
    assert ("assistant", "text", "second try") in texts
    assert all(m.text != "first try" and m.text != "date note" for m in conv.messages)
    assert conv.title == "Fix my SQL"
    assert conv.url == "https://claude.ai/chat/u1"


def test_claude_old_export_without_parents_or_content():
    data = [
        {"uuid": "u2", "name": "Old", "chat_messages": [{"sender": "human", "text": "hi there"}, {"sender": "assistant", "text": "hello"}]}
    ]
    [conv] = exports.parse_claude(data)
    assert [m.text for m in conv.messages] == ["hi there", "hello"]


def test_gemini_json_and_html_are_read_once(tmp_path):
    folder = tmp_path / "Takeout" / "My Activity" / "Gemini Apps"
    folder.mkdir(parents=True)
    records = [
        {
            "header": "Gemini Apps",
            "title": "Prompted Plan a trip to Chiloé",
            "time": "2026-11-09T21:15:42.000Z",
            "safeHtmlItem": [{"html": "<p>Day 1: <strong>Ancud</strong></p><ul><li>ferry</li></ul>"}],
        },
        {"header": "Gemini Apps", "title": "Used Gemini Apps", "time": "2026-11-09T21:00:00.000Z"},
    ]
    (folder / "MyActivity.json").write_text(json.dumps(records), encoding="utf-8")
    html = (
        '<html lang="en"><body><div class="outer-cell"><div class="mdl-grid">'
        '<div class="header-cell"><p class="mdl-typography--title">Gemini Apps<br></p></div>'
        '<div class="content-cell mdl-typography--body-1">Prompted\u00a0Plan a trip to Chiloé<br>'
        "Nov 9, 2026, 9:15:42\u202fPM UTC<br><p>Day 1: Ancud</p></div></div></div></body></html>"
    )
    (folder / "MyActivity.html").write_text(html, encoding="utf-8")
    result = exports.load([tmp_path])
    assert result.skipped == 1
    [conv] = result.conversations
    assert conv.messages[0].text == "Plan a trip to Chiloé"
    assert "Ancud" in conv.messages[1].text


def test_gemini_html_alone():
    html = (
        '<div class="outer-cell"><div class="header-cell"><p>Gemini Apps</p></div>'
        '<div class="content-cell mdl-typography--body-1">Prompted\u00a0two lines<br>of prompt<br>'
        "Dec 1, 2026, 8:00:00\u202fAM PST<br>An answer</div></div>"
    )
    convs, skipped = exports.parse_gemini_html(html)
    assert skipped == 0
    assert convs[0].messages[0].text == "two lines\nof prompt"
    assert convs[0].messages[1].text == "An answer"


def test_claude_code_skips_tool_results_and_command_noise():
    lines = [
        {"type": "user", "sessionId": "s1", "timestamp": "2026-11-02T10:00:00Z", "message": {"role": "user", "content": "add tests"}},
        {
            "type": "user",
            "sessionId": "s1",
            "timestamp": "2026-11-02T10:00:01Z",
            "message": {"role": "user", "content": "<command-name>/clear</command-name>"},
        },
        {
            "type": "assistant",
            "sessionId": "s1",
            "timestamp": "2026-11-02T10:00:05Z",
            "message": {
                "role": "assistant",
                "model": "claude-sonnet-5-6",
                "usage": {"input_tokens": 10, "output_tokens": 5},
                "content": [{"type": "text", "text": "done"}, {"type": "tool_use", "input": {"cmd": "pytest"}}],
            },
        },
        {
            "type": "user",
            "sessionId": "s1",
            "timestamp": "2026-11-02T10:00:06Z",
            "message": {"role": "user", "content": [{"type": "tool_result", "content": "3 passed"}]},
        },
    ]
    conv = exports.parse_claude_code([json.dumps(x) for x in lines], "s1.jsonl")
    assert [m.text for m in conv.user_messages] == ["add tests"]
    assert conv.messages[1].usage == {"input_tokens": 10, "output_tokens": 5}
    assert conv.messages[2].usage is None


def test_codex_reads_user_and_agent_messages():
    lines = [
        {"timestamp": "2026-11-02T10:00:00Z", "type": "session_meta", "payload": {"id": "abc"}},
        {"timestamp": "2026-11-02T10:00:00Z", "type": "turn_context", "payload": {"model": "gpt-6-2-sol"}},
        {
            "timestamp": "2026-11-02T10:00:00Z",
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "<environment_context>x</environment_context>"},
        },
        {"timestamp": "2026-11-02T10:00:01Z", "type": "event_msg", "payload": {"type": "user_message", "message": "fix the build"}},
        {"timestamp": "2026-11-02T10:00:02Z", "type": "event_msg", "payload": {"type": "agent_message", "message": "fixed"}},
        {
            "timestamp": "2026-11-02T10:00:02Z",
            "type": "event_msg",
            "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 100, "output_tokens": 9}}},
        },
    ]
    conv = exports.parse_codex([json.dumps(x) for x in lines], "rollout.jsonl")
    assert conv.id == "abc"
    assert [m.text for m in conv.user_messages] == ["fix the build"]
    assert conv.messages[1].model == "gpt-6-2-sol"
    assert conv.messages[-1].usage["input_tokens"] == 100


def test_load_reports_missing_and_broken_files(tmp_path):
    bad = tmp_path / "conversations.json"
    bad.write_text("{not json", encoding="utf-8")
    result = exports.load([bad, tmp_path / "nope.json"])
    assert len(result.warnings) == 2


def test_source_filter(tmp_path):
    (tmp_path / "conversations.json").write_text(json.dumps([chatgpt_conversation()]), encoding="utf-8")
    assert exports.load([tmp_path], sources=["claude"]).conversations == []
    assert len(exports.load([tmp_path], sources=["chatgpt"]).conversations) == 1


@pytest.mark.parametrize(("text", "low", "high"), [("hello world, how are you?", 4, 9), ("你好世界", 4, 4), ("", 0, 0)])
def test_estimate_tokens(text, low, high):
    assert low <= exports.estimate_tokens(text) <= high


def test_html_to_text_keeps_lists():
    assert exports.html_to_text("<p>a &amp; b</p><ul><li>one</li><li>two</li></ul>") == "a & b\n\n- one\n- two"


def test_nested_zip(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as archive:
        archive.writestr("conversations.json", json.dumps([chatgpt_conversation("z")]))
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.writestr("takeout.zip", inner.getvalue())
    assert [c.id for c in exports.load([outer]).conversations] == ["z"]
