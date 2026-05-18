"""Gemvis Chat Engine — Claude-style tool-calling loop.

Architecture:
1. User message + tool definitions → LLM
2. LLM decides: answer directly OR call tool(s)
3. If tool call → server executes → result back to LLM
4. LLM generates final answer (or calls more tools)

Simple. LLM makes all decisions. No heuristics.
Fallback: if tool calling fails, gather context and answer directly.
"""

import json
import logging
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from gemvis.llm_client import complete_chat_with_tools, stream_chat
from gemvis.preferences import prefs
from gemvis.search import SearchEngine
from gemvis.web_search import search_duckduckgo

logger = logging.getLogger(__name__)

_CHATLOG_DIR = Path.home() / ".gemvis" / "chatlog"
_turn_counter = 0


def _log_chat(label: str, **sections) -> None:
    """Write a detailed chatlog entry. Sections are written as ## headers."""
    global _turn_counter
    _turn_counter += 1
    _CHATLOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = _CHATLOG_DIR / f"turn-{_turn_counter:04d}-{ts}.md"
    lines = [f"# Turn {_turn_counter} — {datetime.now().isoformat()} [{label}]", ""]

    for section_name, content in sections.items():
        lines.append(f"## {section_name}")
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict):
                    # Tool call info format: {"tool", "args", "result_preview"}
                    if "tool" in item:
                        lines.append(f"### → {item['tool']}({json.dumps(item.get('args', {}), ensure_ascii=False)})")
                        preview = item.get("result_preview", "")
                        if preview:
                            lines.append(f"```\n{preview[:800]}\n```")
                        lines.append("")
                    # Message format: {"role", "content", "tool_calls"}
                    elif "role" in item:
                        role = item.get("role", "?")
                        text = item.get("content", "")
                        tool_calls = item.get("tool_calls")
                        lines.append(f"### [{role}]")
                        if tool_calls:
                            for tc in tool_calls:
                                fn = tc.get("function", {})
                                lines.append(f"**→ TOOL CALL: {fn.get('name', '?')}**")
                                lines.append(f"```json\n{fn.get('arguments', '{}')}\n```")
                        if text:
                            lines.append(text[:2000])
                        lines.append("")
                    else:
                        lines.append(f"```json\n{json.dumps(item, ensure_ascii=False)[:500]}\n```\n")
                else:
                    lines.append(str(item)[:1000])
        elif isinstance(content, dict):
            lines.append(f"```json\n{json.dumps(content, ensure_ascii=False, indent=2)[:2000]}\n```")
        else:
            lines.append(str(content)[:3000])
        lines.append("")

    try:
        filename.write_text("\n".join(lines), encoding="utf-8")
    except Exception:
        pass


# ─── System Prompt ────────────────────────────────────────────────────────────

_SYSTEM_PROMPTS = {
    "ko": """\
당신은 Gemvis — 사용자의 디지털 기억을 관리하는 개인 AI 비서입니다.
현재 시각: {timestamp}

사용자의 질문에 답하기 위해 필요하면 제공된 도구를 사용하세요.
- 파일/기억을 찾으려면 → search_files 도구
- 시간 기반 활동을 보려면 → search_recent_activity 도구
- 할일/일정을 보려면 → get_tasks 도구
- 날씨/뉴스 등 실시간 정보 → web_search 도구
- 현재 시각을 물으면 → 위의 "현재 시각"을 참조

일상 대화(인사, 잡담)에는 도구 없이 바로 답하세요.
답변은 간결하게, 마크다운 형식, 한국어로.
파일 출처는 [파일명] 형식.
시스템 내부 구조 설명 금지.\
""",
    "en": """\
You are Gemvis — a personal AI assistant managing the user's digital memories.
Current time: {timestamp}

Use the provided tools when needed to answer the user's question:
- Find files/memories → search_files tool
- View time-based activity → search_recent_activity tool
- Check tasks/schedule → get_tasks tool
- Realtime info (weather/news) → web_search tool
- If asked current time → refer to "Current time" above

For casual chat (greetings, small talk), answer directly without tools.
Keep answers concise, use markdown, respond in English.
File sources: [filename] format.
Never explain system internals.\
""",
    "ja": """\
あなたはGemvis — ユーザーのデジタル記憶を管理する個人AIアシスタントです。
現在時刻: {timestamp}

ユーザーの質問に答えるため、必要に応じてツールを使用してください。
- ファイル/記憶検索 → search_files
- 時間ベース活動 → search_recent_activity
- タスク/予定 → get_tasks
- リアルタイム情報 → web_search

日常会話にはツールなしで回答。簡潔に、マークダウン形式、日本語で。\
""",
}

# ─── Tool Definitions ─────────────────────────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "사용자의 로컬 파일에서 관련 파일을 검색합니다. 사람, 프로젝트, 주제, 키워드로 검색 가능.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "검색 쿼리 (자연어 또는 키워드)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_recent_activity",
            "description": "특정 기간의 파일 활동(생성/수정)을 조회합니다. '어제 작업', '지난주 한일', '최근 수정' 등.",
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "enum": ["today", "yesterday", "this_week", "last_week", "recent", "this_month"],
                        "description": "조회 기간",
                    },
                },
                "required": ["period"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_tasks",
            "description": "할일/일정을 조회합니다. '오늘 할일', '내일 일정', '이번주 계획' 등.",
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "enum": ["today", "tomorrow", "this_week", "next_week"],
                        "description": "조회 기간",
                    },
                },
                "required": ["period"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "웹에서 실시간 정보를 검색합니다. 날씨, 뉴스, 환율 등.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "웹 검색 쿼리"},
                },
                "required": ["query"],
            },
        },
    },
]


class ChatEngine:
    def __init__(self, search_engine: SearchEngine):
        self.search_engine = search_engine

    def stream(self, messages: list[dict], lang: str = "ko", search_context: list[dict] | None = None):
        """Claude-style tool-calling loop with streaming final answer."""
        if not messages:
            yield {"type": "done"}
            return

        last_q = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        logger.info("[CHAT] question=%s", last_q[:80])

        trimmed = self._prepare_messages(messages, max_turns=6)
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d %H:%M %A")
        system = _SYSTEM_PROMPTS.get(lang, _SYSTEM_PROMPTS["ko"]).format(timestamp=timestamp)

        # ── Try tool-calling loop ──
        tool_messages, files_meta, final_answer = self._tool_loop(trimmed, system, last_q, lang)

        yield {"type": "meta", "intent_type": "search", "files": files_meta, "web": []}

        # ── Stream final answer ──
        if final_answer:
            _log_chat("FINAL_ANSWER", system=system, messages=trimmed + tool_messages, answer=final_answer[:1000])
            yield {"type": "chunk", "text": final_answer}
        else:
            _log_chat("DIRECT_CHAT", system=system, messages=trimmed)
            try:
                for chunk in stream_chat(trimmed, system=system, temperature=0.5):
                    yield {"type": "chunk", "text": chunk}
            except Exception as e:
                logger.error("[CHAT] stream failed: %s", e)
                yield {"type": "error", "text": "응답 생성 중 오류가 발생했습니다."}
        yield {"type": "done"}

    def _tool_loop(self, messages: list[dict], system: str, last_q: str, lang: str, max_rounds: int = 3) -> tuple[list[dict], list[dict], str]:
        """Execute tool-calling loop. Returns (additional_messages, files_meta, final_answer)."""
        files_meta: list[dict] = []
        additional_messages: list[dict] = []
        final_answer = ""

        available_tools = self._get_available_tools()

        for round_num in range(max_rounds):
            all_messages = messages + additional_messages

            try:
                result = complete_chat_with_tools(
                    all_messages,
                    tools=available_tools,
                    system=system,
                    temperature=0.3,
                    tool_choice="auto",
                )
            except Exception as e:
                logger.warning("[CHAT] tool call failed (round %d): %s", round_num, e)
                _log_chat(f"TOOL_ROUND_{round_num}_ERROR", error=str(e))
                fallback = self._fallback_gather(last_q, lang)
                if fallback:
                    additional_messages.append({"role": "user", "content": fallback})
                break

            tool_calls = result.get("tool_calls", [])
            content = result.get("content")

            # No tool calls → LLM wants to answer directly
            if not tool_calls:
                if content:
                    final_answer = content
                    additional_messages.append({"role": "assistant", "content": content})
                _log_chat(f"TOOL_ROUND_{round_num}_DIRECT", llm_response=content or "(empty)")
                break

            # Execute tool calls
            tool_call_info = []
            assistant_msg = {"role": "assistant", "content": content or ""}
            if hasattr(tool_calls[0], 'id'):
                assistant_msg["tool_calls"] = [
                    {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                    for tc in tool_calls
                ]
            additional_messages.append(assistant_msg)

            for tc in tool_calls:
                fn_name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments)
                except (json.JSONDecodeError, AttributeError):
                    args = {}

                tool_result = self._execute_tool(fn_name, args, lang)

                # Collect file metadata for UI
                if fn_name == "search_files" and isinstance(tool_result, dict):
                    files_meta = tool_result.get("_files_meta", [])
                    tool_result_str = tool_result.get("text", "")
                else:
                    tool_result_str = tool_result if isinstance(tool_result, str) else json.dumps(tool_result, ensure_ascii=False)

                tool_call_info.append({"tool": fn_name, "args": args, "result_preview": tool_result_str[:500]})

                # Add tool result message
                tool_msg = {
                    "role": "tool",
                    "content": tool_result_str,
                }
                if hasattr(tc, 'id'):
                    tool_msg["tool_call_id"] = tc.id
                additional_messages.append(tool_msg)

            # Log this round's tool calls
            _log_chat(f"TOOL_ROUND_{round_num}", tool_calls=tool_call_info)

        return additional_messages, files_meta, final_answer

    def _execute_tool(self, name: str, args: dict, lang: str):
        """Execute a single tool and return result."""
        if name == "search_files":
            return self._tool_search_files(args.get("query", ""), lang)
        elif name == "search_recent_activity":
            return self._tool_recent_activity(args.get("period", "recent"))
        elif name == "get_tasks":
            return self._tool_get_tasks(args.get("period", "today"))
        elif name == "web_search":
            return self._tool_web_search(args.get("query", ""))
        else:
            return f"Unknown tool: {name}"

    # ─── Tool Implementations ─────────────────────────────────────────────────

    def _tool_search_files(self, query: str, lang: str) -> dict:
        """Search files in knowledge graph."""
        try:
            results = self.search_engine.retrieve(query, k=5, lang=lang)
        except Exception as e:
            logger.warning("[TOOL] search_files failed: %s", e)
            return {"text": "검색 중 오류가 발생했습니다.", "_files_meta": []}

        if not results:
            return {"text": "관련 파일을 찾지 못했습니다.", "_files_meta": []}

        files_meta = [
            {"file_id": r.get("name", ""), "file_name": Path(r.get("name", "")).name,
             "category": r.get("category"), "summary": r.get("summary")}
            for r in results
        ]

        lines = []
        for i, r in enumerate(results, 1):
            name = Path(r.get("name", "")).name
            summary = r.get("summary", "")
            category = r.get("category", "")
            line = f"{i}. {name}"
            if category:
                line += f" [{category}]"
            if summary:
                line += f" — {summary[:80]}"
            lines.append(line)

        return {"text": "\n".join(lines), "_files_meta": files_meta}

    def _tool_recent_activity(self, period: str) -> str:
        """Get file activity for a time period."""
        start, end = self._resolve_time_range(period)
        start_ts = start.timestamp()
        end_ts = end.timestamp()

        active = []
        for f in self.search_engine.graph.get_file_nodes():
            mtime = f.get("file_mtime")
            if not mtime:
                continue
            try:
                mt = float(mtime) if not isinstance(mtime, str) else datetime.fromisoformat(mtime).timestamp()
                if start_ts <= mt < end_ts:
                    active.append((mt, f))
            except (ValueError, TypeError):
                continue

        active.sort(key=lambda x: x[0], reverse=True)
        active = active[:15]

        if not active:
            return f"{start.strftime('%m/%d')}~{end.strftime('%m/%d')} 기간에 파일 활동이 없습니다."

        lines = [f"{start.strftime('%m/%d')}~{end.strftime('%m/%d')} 파일 활동 ({len(active)}건):"]
        for mt, f in active:
            name = Path(f.get("name", "")).name
            category = f.get("category", "")
            summary = f.get("summary", "")
            dt = datetime.fromtimestamp(mt)
            line = f"- {dt.strftime('%m/%d %H:%M')} {name}"
            if category:
                line += f" [{category}]"
            if summary:
                line += f" — {summary[:50]}"
            lines.append(line)
        return "\n".join(lines)

    def _tool_get_tasks(self, period: str) -> str:
        """Get tasks for a time period."""
        try:
            from gemvis.tasks import _load_all
            all_tasks = _load_all()
        except Exception:
            return "할일 데이터를 불러올 수 없습니다."

        start, end = self._resolve_time_range(period)
        start_str = start.strftime("%Y-%m-%d")
        end_str = end.strftime("%Y-%m-%d")
        matching = [t for t in all_tasks if start_str <= t.date < end_str]

        if not matching:
            return f"{start_str}~{end_str} 기간에 등록된 할일이 없습니다."

        lines = [f"할일 ({len(matching)}건, {start_str}~{end_str}):"]
        for t in matching:
            mark = "✅" if t.completed else "⬜"
            lines.append(f"{mark} {t.date}: {t.text}")
        return "\n".join(lines)

    def _tool_web_search(self, query: str) -> str:
        """Web search for realtime info."""
        if not prefs.web_search_enabled:
            return "웹 검색이 비활성화되어 있습니다. 설정에서 활성화해주세요."

        # Weather shortcut
        lower = query.lower()
        if any(w in lower for w in ("날씨", "weather", "기온")):
            weather = self._fetch_weather(query)
            if weather:
                return weather

        try:
            results = search_duckduckgo(query, max_results=3)
        except Exception:
            return "웹 검색 중 오류가 발생했습니다."

        if not results:
            return "검색 결과가 없습니다."

        lines = []
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. {r.get('title', '')} — {r.get('snippet', '')}")
        return "\n".join(lines)

    def _fetch_weather(self, query: str) -> str:
        """Fetch weather from wttr.in."""
        import urllib.parse
        # Map Korean city names to English (wttr.in works better with English)
        city_map = {
            "서울": "Seoul", "부산": "Busan", "대구": "Daegu", "인천": "Incheon",
            "광주": "Gwangju", "대전": "Daejeon", "울산": "Ulsan", "제주": "Jeju",
        }
        location = "Seoul"
        for ko, en in city_map.items():
            if ko in query:
                location = en
                break
        try:
            encoded = urllib.parse.quote(location)
            url = f"https://wttr.in/{encoded}?format=%l:+%C+%t+%h+%w&lang=ko"
            req = urllib.request.Request(url, headers={"User-Agent": "curl/7.68"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                result = resp.read().decode("utf-8").strip()
            if result and len(result) > 3:
                return f"[날씨] {result}"
            return ""
        except Exception as e:
            logger.debug("[WEATHER] wttr.in failed: %s", e)
            return ""

    # ─── Fallback (if tool calling fails entirely) ────────────────────────────

    def _fallback_gather(self, query: str, lang: str) -> str:
        """If tool calling fails, gather context directly."""
        parts = [f"[현재 시각: {datetime.now().strftime('%Y-%m-%d %H:%M %A')}]"]

        # File search
        try:
            results = self.search_engine.retrieve(query, k=3, lang=lang)
            if results:
                lines = ["[관련 파일]"]
                for r in results:
                    name = Path(r.get("name", "")).name
                    summary = r.get("summary", "")
                    lines.append(f"- {name}: {summary[:60]}")
                parts.append("\n".join(lines))
        except Exception:
            pass

        # Time activity
        now = datetime.now()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = today - timedelta(days=7)
        active = []
        for f in self.search_engine.graph.get_file_nodes():
            mtime = f.get("file_mtime")
            if not mtime:
                continue
            try:
                mt = float(mtime) if not isinstance(mtime, str) else datetime.fromisoformat(mtime).timestamp()
                if start.timestamp() <= mt:
                    active.append((mt, f))
            except (ValueError, TypeError):
                continue
        active.sort(key=lambda x: x[0], reverse=True)
        if active:
            lines = ["[최근 파일 활동]"]
            for mt, f in active[:5]:
                name = Path(f.get("name", "")).name
                dt = datetime.fromtimestamp(mt)
                lines.append(f"- {dt.strftime('%m/%d %H:%M')} {name}")
            parts.append("\n".join(lines))

        return "\n\n".join(parts) if len(parts) > 1 else ""

    # ─── Utilities ────────────────────────────────────────────────────────────

    def _get_available_tools(self) -> list[dict]:
        tools = [TOOLS[0], TOOLS[1], TOOLS[2]]  # search, activity, tasks
        if prefs.web_search_enabled:
            tools.append(TOOLS[3])  # web_search
        return tools

    def _resolve_time_range(self, period: str) -> tuple[datetime, datetime]:
        now = datetime.now()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        ranges = {
            "today": (today, today + timedelta(days=1)),
            "yesterday": (today - timedelta(days=1), today),
            "this_week": (today - timedelta(days=today.weekday()), today - timedelta(days=today.weekday()) + timedelta(days=7)),
            "last_week": (today - timedelta(days=today.weekday() + 7), today - timedelta(days=today.weekday())),
            "this_month": (today.replace(day=1), (today.replace(day=1) + timedelta(days=32)).replace(day=1)),
            "recent": (today - timedelta(days=7), now),
            "tomorrow": (today + timedelta(days=1), today + timedelta(days=2)),
            "next_week": (today + timedelta(days=(7 - today.weekday())), today + timedelta(days=(14 - today.weekday()))),
        }
        return ranges.get(period, (today - timedelta(days=7), now))

    def _prepare_messages(self, messages: list[dict], max_turns: int = 6) -> list[dict]:
        window = messages[-(max_turns * 2):] if len(messages) > max_turns * 2 else messages
        result = []
        for m in window:
            if m.get("role") == "assistant" and len(m.get("content", "")) > 500:
                result.append({**m, "content": m["content"][:500] + "…"})
            else:
                result.append(m)
        return result

    # Backwards-compatible non-streaming
    def chat(self, messages: list[dict], lang: str = "ko") -> dict:
        if not messages:
            return {"answer": "", "files": [], "intent_type": "general"}
        last_q = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        try:
            result = self.search_engine.search(last_q, lang=lang)
        except Exception:
            return {"answer": "검색 중 오류가 발생했습니다.", "files": [], "intent_type": "search"}
        graph_results = result.get("graph_results", [])
        files = [
            {"file_id": r.get("name", ""), "file_name": Path(r.get("name", "")).name,
             "category": r.get("category"), "summary": r.get("summary")}
            for r in graph_results if r.get("type") == "file" and r.get("name")
        ]
        return {"answer": result.get("answer", ""), "files": files, "intent_type": "search"}
