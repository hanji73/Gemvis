# Gemvis

> **🌐 Language:** **🇺🇸 English (current)** · [🇰🇷 한국어](README_ko.md)

## Solving Information Inequality in the AI Era

> **"As AI advances, the information we must process grows exponentially.  
> But human cognitive capacity remains constant.  
> We don't lose information because we can't save it — we lose it because we save too much to ever find it again."**

**Gemvis** = **Gem**ma + Jar**vis** + Vi**sion**

**Privacy-First On-Device Personal Knowledge Graph Assistant**

An on-device AI that automatically turns your chaotic file system into an intelligent, searchable knowledge graph — **without sending a single byte to the cloud**.

- 🔒 **100% local** — Zero cloud, zero subscriptions, zero surveillance
- 🧠 **Automatic insights** — Point at a folder, get instant analysis of every file
- 🕸️ **Relationship memory** — Not just search, but knowledge graph exploration
- 🎨 **Visual navigation** — Interactive graph view of how your files connect

> **Powered by Gemma 4 E2B-it** — The first truly portable LLM (~2GB) that makes on-device AI accessible to everyone.

## 🎥 Demo Video

**[▶️ Watch the demo on YouTube (1:49)](https://www.youtube.com/watch?v=AnukQ1isDCk)** — showcasing file analysis, knowledge graph, and natural language search!

![Gemvis dashboard — file status, 4-state badges, knowledge graph distribution, category stats](docs/images/dashboard-overview.png)

---

## 🚀 Quick Start (one click)

### Windows

- Double-click `scripts\setup_windows.bat` — installs deps + llama.cpp + frontend build
- Double-click `scripts\start_windows.bat` — boots llama-server + backend + opens the browser

You can also run them directly in PowerShell: `.\scripts\setup_windows.ps1`, `.\scripts\start_windows.ps1`.

### macOS / Linux / WSL

```bash
./scripts/setup_mac.sh
./scripts/start_mac.sh
```

Your browser opens at `http://localhost:8000`. For manual/advanced setup see [Getting started](#getting-started) below.

---

## 📚 Documentation

### Essential docs

- [docs/ARCHITECTURE_V2.md](docs/ARCHITECTURE_V2.md) — System architecture + 4-state file processing
- [docs/FEATURES_SIDEBAR.md](docs/FEATURES_SIDEBAR.md) — Feature specification
- [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — Development setup guide
- API documentation — Available at `http://localhost:8000/docs` (Swagger UI) when running

For the full documentation tree, see [docs/README.md](docs/README.md).

---

## Core Features

- **Auto file analysis** — Gemma 4 (local) classifies, summarizes, tags, and extracts entities from text/image/PDF files
- **Knowledge graph** — files ↔ people ↔ places ↔ projects ↔ events ↔ dates ↔ tags, built automatically (RDF/Turtle)
- **Hybrid search** — **SPARQL** structural queries (exact match + relation traversal) **combined with embedding vector similarity** (semantic match)
- **Spotlight UI** — `Ctrl+K` from anywhere to summon the search bar
- **Conversational search** — "Continue in chat" button seamlessly transfers Spotlight results to the Search tab for follow-up questions
- **Graph focus** — `Ctrl+Alt+V` on a search result highlights that file in the knowledge graph view
- **Live watching** — filesystem changes trigger analysis instantly
- **Open folder** — Enter on a search result reveals the file in the OS file manager (Windows/macOS/Linux/WSL2)
- **Responsive UI** — Auto-fits QHD/4K monitors, no horizontal whitespace on any resolution

---

## Usage Flow

```
Ctrl+K  →  "meetings about LLM last week"  →  AI answer + file list
                                                 │
                                            Enter: open folder
                                            Ctrl+Alt+V: view in graph
                                            "Continue in chat": transfer to Search tab
                                                 │
                                       Knowledge-graph highlight view
                                       OR conversational follow-up in Search tab
                                                 │
                                           ← search (state preserved)
```

---

## Project Structure

```
gemvis/
  api.py                # FastAPI backend + lifecycle (embedding warmup)
  config.py             # Config (LLM endpoint, watch dirs, graph/embedding paths)
  insight.py            # GemInsight dataclass + Gemma 4 tool calling
  llm_client.py         # OpenAI-compatible LLM client wrapper
  knowledge_graph.py    # rdflib-based KG + SPARQL query engine (TTL/RDF)
  embeddings.py         # Local EmbeddingGemma search-vector store
  watcher.py            # Filesystem watching (watchdog) + 2-stage hydration
  search.py             # Hybrid search (LLM intent + KG + embedding re-rank)

frontend/               # Vite + React + TypeScript
  src/
    App.tsx             # Routing + sidebar + global shortcuts
    Spotlight.tsx       # Ctrl+K overlay search UI
    api.ts              # API client (v2 FileRecord unified)
    types.ts            # Shared types (mirrors backend Pydantic)
    pages/
      Dashboard.tsx     # Stats + paginated file list with 4-state badges
      GraphView.tsx     # Force-directed KG viewer with focus highlight
      Search.tsx        # Conversational chat search UI
      Settings.tsx      # Config + watcher control + work schedule

scripts/
  setup_windows.bat     # Windows one-click install (double-click)
  setup_windows.ps1     # ... PowerShell driver
  start_windows.bat     # Windows one-click run (double-click)
  start_windows.ps1     # ... PowerShell driver
  setup_mac.sh          # macOS/Linux/WSL one-click install
  start_mac.sh          # macOS/Linux/WSL one-click run

run.py                  # Entry point (uvicorn)
```

---

## LLM Prompts Reference

All LLM inference runs **on-device** with **privacy-first** design. Here's where each prompt is defined:

### 1. **File Analysis** ([gemvis/insight.py](gemvis/insight.py#L28-L127))

**System prompt** (line 28):

```python
"You are a file analysis assistant. Analyze the given file and extract structured metadata. 
Use the analyze_file function to return your analysis. 
Write all natural-language fields (summary, tags) in {language}."
```

**Tool calling schema** (`analyze_file` function):

- **Fields**: `category`, `summary`, `tags`, `entities` (people/places/projects/dates/events), `relations`, `risk_level`
- **Categories**: memo, photo, screenshot, document, voice_memo, code, data, other
- **Supports**: Text files, PDFs, **Images (Vision API + Tool Calling)**

### 2. **Daily Summary** ([gemvis/summary.py](gemvis/summary.py#L31-L51))

```python
SUMMARY_PROMPT = """
You are summarizing one day of a user's file activity for Gemvis, a local file assistant.

DATE: {date}
PERIOD: {period}   # work = work hours, personal = personal hours
WINDOW: {window}

FILE ACTIVITY (grouped by file, most recent action):
{activity}

Your task:
1. Write a concise summary of what the user did during this period in {language}.
2. 2-4 short paragraphs or a bullet list (whichever is clearer).
3. Group by topic/project when possible.
4. Mention total counts (created/modified/deleted) briefly.
5. If the activity list is empty, simply say there was no significant activity.

Return ONLY the summary text in {language}. No JSON, no markdown fences, no preamble.
"""
```

### 3. **Task Evaluation** ([gemvis/tasks.py](gemvis/tasks.py#L226-L252))

```python
EVAL_PROMPT = """
You evaluate whether the user's to-do items for {date} were accomplished,
using ONLY the file activity on that day.

TO-DO ITEMS (id → text):
{tasks_block}

FILES ACTIVE ON {date} (path · category · summary · tags · entities):
{files_block}

For each to-do, decide:
- completed: true ONLY if the file activity provides clear evidence the item was done.
- related_files: list of file paths (from the FILES list above) that are evidence. Empty if none.
- evidence: ONE short sentence in Korean explaining your decision.

Return ONLY a JSON object of this exact shape, no prose, no markdown fences:
{
  "<task_id>": {"completed": true, "related_files": ["/abs/path"], "evidence": "..."},
  ...
}

Rules:
- Use EXACT task_id strings from above as JSON keys.
- A file counts as evidence only if its summary/tags/entities clearly match the to-do text.
- When unsure, set completed=false. Never guess.
- related_files must be paths from the FILES list — never invent paths.
"""
```

### 4. **Search Intent Parsing** ([gemvis/search.py](gemvis/search.py#L11-L99))

```python
INTENT_PROMPT = """
You are a search intent parser for Gemvis, a personal file assistant.
The user's files are stored in a knowledge graph with nodes of type:
  file, person, place, project, event, date, tag

The search uses HYBRID matching:
  1. `search_terms` → EXACT/substring match on node names, tags, categories
     (fast, precise — use for named entities, dates, explicit tags)
  2. `semantic_query` → EMBEDDING similarity against file summaries+tags
     (fuzzy, meaning-based — use for topics, feelings, subjects, descriptions)

Given the user's question, output a JSON object with these fields:

- "search_terms": list[str]
  Structural keywords the user literally mentions (proper nouns, dates as YYYY-MM-DD, explicit tags)
- "node_types": list[str]
  Filter to specific node types if the user explicitly asks (e.g. "누가" → ["person"])
- "categories": list[str]
  STRICT category filter (photo/screenshot/document/memo/voice_memo/code/data/other)
- "semantic_query": str
  A short Korean phrase (2-6 words) describing the TOPIC/MEANING
- "intent": brief one-line description of what the user wants

EXAMPLES:
Q: "지난달 김과장이랑 간 식당 어디였어?"
A: {"search_terms": ["김과장"], "semantic_query": "식당 외식 모임", ...}

Q: "Gemvis 프로젝트 관련 회의록 찾아줘"
A: {"search_terms": ["Gemvis"], "semantic_query": "회의록 프로젝트 논의", ...}
"""
```

### 5. **Chat Answer Generation** ([gemvis/chat.py](gemvis/chat.py#L39-L46))

```python
FILE_ANSWER_SYSTEM = """
당신은 Gemvis 개인 AI 비서입니다.
제공된 파일 요약을 바탕으로 사용자 질문에 답변하세요.
- 파일에서 찾은 정보를 언급할 때는 반드시 "[파일명]" 형식으로 출처를 표시하세요.
- 답변 마지막에 "---\n**참고 파일:** 파일1, 파일2, ..." 형식으로 출처를 정리하세요.
- 마크다운 형식으로 답변하세요.
- 파일 정보가 불충분하면 솔직히 알려주세요.
"""
```

### Prompt Design Principles

1. **Language-aware**: All prompts support `ko`/`en`/`ja`/`zh` via `lang` parameter
2. **Structured output**: Tool Calling (function calling) ensures reliable JSON parsing
3. **Privacy-first**: No external API calls, all data stays on device
4. **Context-efficient**: Prompts are concise to minimize token usage with ~2GB models

---

## Getting Started

### 0. Prepare a local LLM server

Gemvis talks to any **OpenAI-compatible endpoint**. The setup script installs
llama.cpp and downloads the model automatically, but here's the manual path:

**llama.cpp (recommended)**

```powershell
# Windows
winget install llama.cpp

# auto-download + serve
llama-server -hf unsloth/gemma-4-E2B-it-GGUF:Q4_K_M -ngl 999 --host 0.0.0.0 --port 8080
```

### 1. Environment

```bash
cp .env.example .env
```

Example `.env`:

```env
# LLM endpoint (OpenAI-compatible)
LLM_BASE_URL=http://127.0.0.1:8080/v1
LLM_API_KEY=none
LLM_MODEL=unsloth/gemma-4-E2B-it-GGUF:Q4_K_M

# (optional) watch folder — default: ~/gemvis_watch
GEMVIS_WATCH_DIR=/absolute/path/to/watch

# (optional) graph / embedding store paths — default: ~/.gemvis/
GEMVIS_GRAPH_PATH=~/.gemvis/graph.ttl
GEMVIS_EMBEDDINGS_PATH=~/.gemvis/embeddings.npz
```

### 2. Backend deps

**Python 3.11 is strongly recommended** (rdflib / pyparsing compatibility):

```bash
# macOS/Linux
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Windows
python3.11 -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```

Semantic folders and vector re-ranking use `google/embeddinggemma-300m` (~1.3 GB). Accept the
[Gemma license](https://huggingface.co/google/embeddinggemma-300m), authenticate locally, and download it once:

```bash
venv/bin/hf auth login
venv/bin/python scripts/download_models.py embeddinggemma-300m
```

The snapshot is stored under `models/embeddinggemma-300m/`; Hugging Face's working cache stays project-local under `models/.cache/huggingface/`.

> ⚠️ **Python 3.13 / 3.14 have pyparsing issues** — stick with 3.11.

### 3. Frontend build

```bash
cd frontend
npm install
npm run build
cd ..
```

### 4. Run

```bash
python run.py
```

Open `http://localhost:8000`. EmbeddingGemma loads lazily only when vector work is requested.

---

## Using Gemvis

### Adding files → auto analysis

1. In the **Settings** tab, pick the folder(s) to watch.
2. Click **Start Watching**, or run **Scan Existing Files** for a bulk pass.
3. Added/modified files are analyzed and added to the graph automatically.

### Search (Spotlight)

| Shortcut | Action |
|----------|--------|
| `Ctrl+K` / `Cmd+K` | Toggle Spotlight (preserves previous query/results) |
| `↑` / `↓` | Move through results |
| `Enter` | Open the selected file's folder (OS file manager) |
| `Ctrl+Alt+V` | Highlight the file in the knowledge graph |
| `Esc` | Close |

After a search completes, click **"Continue in chat"** to transfer the results to the Search tab where you can:
- Ask follow-up questions with file context preserved
- Continue the conversation with the AI assistant
- View debug information about the search process

### Knowledge graph

- Entering via `Ctrl+Alt+V` highlights the selected node + 1-hop neighbors, auto-zooms in
- **← Search** button (or `Ctrl+K`) returns to Spotlight with state preserved
- **Clear highlight** restores the full graph

---

## Development

### Frontend hot reload

```bash
# terminal 1: backend
python run.py

# terminal 2: frontend dev server
cd frontend
npm run dev
```

Open `http://localhost:5173`. API calls are proxied to `:8000` automatically.

### Log monitoring (important!)

When things misbehave, **always tail the logs**:

```bash
# backend (errors, API calls, file processing)
tail -f .gemvis/backend.log

# llama-server (model downloads, inference errors)
tail -f .gemvis/llama-server.log

# both at once
tail -f .gemvis/backend.log .gemvis/llama-server.log
```

**What to look for**:

- `ERROR:` / `Traceback` — Python exceptions
- `500 Internal Server Error` — API failures
- `pyparsing.exceptions.ParseException` — SPARQL parser multithread race (use Python 3.11)
- `Loaded graph with N nodes, M edges` — graph loaded successfully
- `File watcher auto-started` — watcher online

### API docs (auto-generated)

FastAPI generates interactive API docs out of the box:

```bash
./scripts/start_mac.sh
open http://localhost:8000/docs         # Swagger UI (try-it-out)
open http://localhost:8000/redoc        # ReDoc (read-only)
open http://localhost:8000/openapi.json # OpenAPI spec (JSON)
```

### Data storage

| Data | Path | Notes |
|------|------|-------|
| Knowledge graph | `~/.gemvis/graph.ttl` | RDF/Turtle, nodes + edges |
| Embeddings | `~/.gemvis/embeddings.npz` | NumPy archive, vector search |
| Event log | `~/.gemvis/events.ttl` | Create / modify / delete events |
| Backend log | `.gemvis/backend.log` | FastAPI server log |
| LLM log | `.gemvis/llama-server.log` | llama-server log |

### Reset data

```bash
./scripts/stop_mac.sh
rm -rf ~/.gemvis/
./scripts/start_mac.sh
# Then hit "Scan existing files" in Settings.
```

### Python version notes

**Python 3.11 is required**:

| Version | Status | Notes |
|---------|--------|-------|
| 3.11 | ✅ Recommended | rdflib/pyparsing fully compatible |
| 3.12 | ⚠️ Caution | Mostly works, occasional issues |
| 3.13 / 3.14 | ❌ Not recommended | pyparsing multithread race condition |

**Symptom**: `pyparsing.exceptions.ParseException: Expected SelectQuery, found 'ORDER'`

**Fix**:

```bash
brew install python@3.11
rm -rf venv
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Rebuild frontend

Frontend changes require a rebuild to show up in the bundled backend:

```bash
cd frontend
npm run build
ls -lh dist/
```

### Script reference

| Script | Purpose | Notes |
|--------|---------|-------|
| `./scripts/setup_mac.sh` | One-click install | First run or when deps change |
| `./scripts/start_mac.sh` | Backend + LLM server | Foreground (Ctrl+C to stop) |
| `./scripts/stop_mac.sh` | Kill all processes | When a terminal was closed mid-run |

**Debug tips**:

```bash
lsof -ti:8000  # PID holding the backend port
lsof -ti:8080  # PID holding the LLM port

./scripts/stop_mac.sh
lsof -ti:8000 || echo "port 8000 free"
```

---

## Search Architecture

Gemvis uses a 3-engine hybrid: **SPARQL + Embeddings + LLM**.

| Engine | Role | Good for |
|--------|------|----------|
| **SPARQL (KG)** | Structural, exact match (skeleton) | "files mentioning Alice", "dated 2026-03", "tag:meeting" |
| **Embeddings** | Semantic similarity (flesh) | "happy photos", "meeting-note vibes", typos/synonyms |
| **LLM (Gemma 4)** | NL parsing + answer generation | Intent parsing / summary |

### Query flow

```
User question
"Where did we eat with Kim-gwajang last month?"
         ↓
1. Intent parsing (LLM or rule-based)
   search_terms: ["Kim-gwajang"], "2026-03"
   semantic_query: "restaurant dining"
         ↓
2. SPARQL (skeleton) ──┐         ┌── 3. Embeddings (flesh)
   CONTAINS filter     │         │   Re-rank files from (2)
   on name/summary     │         │   against "restaurant dining"
   Expand 1-hop from   │         │   via cosine similarity
   matched entities    │         │   (EmbeddingGemma)
   → 20-50 candidates  │         │   → top N
                      ↓         ↓
         Files first + 1-hop entities (cap 50)
                       ↓
              4. LLM answer (Gemma 4)
              "It was Hongdae Sushi Omakase on 2026-03-15.
               Related file: receipt_20260315.pdf"
```

### Storage

| Data | Format | Path | Access |
|------|--------|------|--------|
| Knowledge graph | RDF/Turtle | `~/.gemvis/graph.ttl` | **SPARQL** (rdflib) |
| Embeddings | numpy .npz | `~/.gemvis/embeddings.npz` | **cosine similarity** |

---

## Supported File Types

| Category | Extensions | Processing |
|----------|-----------|------------|
| **Text** | `.txt` `.md` `.csv` `.json` `.log` | Sent to the LLM directly (up to 10k chars) |
| **Image** | `.png` `.jpg` `.jpeg` `.gif` `.webp` `.bmp` | Base64 data URL to a multimodal LLM |
| **Document** | `.pdf` | Text extracted via `pypdf`, then sent to the LLM |

---

## API Summary

Full interactive API documentation is available at `http://localhost:8000/docs` (Swagger UI) or `/redoc` when the server is running. Key endpoints:

### v2 unified file endpoints (recommended)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/files` | List files (pagination / sort / `status` filter / `include_stats`) |
| GET | `/api/file/{file_id}` | Single file detail (full GemInsight) |
| POST | `/api/file/{file_id}/regenerate` | Re-analyze a file |
| POST | `/api/files/retry-failed` | Re-queue all failed files |

### Graph / Search

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/graph/data` | Nodes + edges JSON (for the graph viewer) |
| DELETE | `/api/graph` | Wipe graph + embeddings + events |
| POST | `/api/search` | NL query → hybrid SPARQL + embedding + LLM answer |

### Watcher

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/watcher/start` / `stop` | Start / stop live watching |
| GET | `/api/watcher/status` | Running? / watch dirs / processed count |
| POST | `/api/watcher/scan` | Background scan of existing files |
| GET | `/api/watcher/progress` | status, total, processed, current_file, eta |
| POST | `/api/watcher/scan/pause` / `resume` | Pause / resume the background scan |

### Summary (Calendar)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/summary?date_from=…&date_to=…` | Summaries in a date range |
| GET | `/api/summary/{date}` | Both work + personal summaries for a day |
| POST | `/api/summary/{date}/{period}` | Generate summary (`period`: `work` \| `personal`) |
| DELETE | `/api/summary/{date}/{period}` | Delete summary |

### Config / File ops

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/config` | Save config (api_key, watch_dirs) |
| GET / POST | `/api/schedule` | Read / write work-hour schedule |
| POST | `/api/file/open-folder` | Reveal file in OS file manager (Win/macOS/Linux/WSL2) |
| GET | `/api/semantic-folders` | Read EmbeddingGemma indexing, clustering, and snapshot status |
| POST | `/api/semantic-folders/index` | Chunk, embed, and cluster completed files in the background |
| POST | `/api/semantic-folders/materialize` | Create a versioned, reversible symlink-folder snapshot |

v1 legacy endpoints (`/api/dashboard`, `/api/insights`, `/api/insight/{id}`, `/api/watcher/files`) are still served but marked `deprecated=True`; use the v2 endpoints going forward.

---

## Tech Stack

### Backend

- **Web**: FastAPI + uvicorn
- **Knowledge graph**: rdflib + SPARQL (`~/.gemvis/graph.ttl`)
- **Embeddings**: `google/embeddinggemma-300m` via Sentence Transformers (768-dim, 100+ languages)
- **LLM client**: `openai` SDK pointed at a local OpenAI-compatible endpoint
- **PDF**: `pypdf` · **File watching**: `watchdog`

### Frontend

- Vite + React 19 + TypeScript
- react-router-dom · react-force-graph-2d · react-markdown · @fullcalendar

### LLM model

- **gemma-4-E2B-it Q4_K_M** (~2 GB GGUF) by default
- Served via llama.cpp / llama-server
- Multimodal (image) support

### Default paths

| Data | Path |
|------|------|
| Knowledge graph | `~/.gemvis/graph.ttl` |
| Embeddings | `~/.gemvis/embeddings.npz` |
| Embedding model | `models/embeddinggemma-300m/` |
| Hugging Face working cache | `models/.cache/huggingface/` |

---

## Supported OSes

| OS | Status |
|----|--------|
| Windows 10/11 | ✅ (primary target) |
| macOS | ✅ (Finder integration via `open -R`) |
| Linux (Ubuntu, …) | ✅ (needs `xdg-open`) |
| WSL2 | ✅ (`\\wsl.localhost\<distro>\…` UNC to Windows Explorer) |

---

## 📖 Academic Foundation

Gemvis addresses a well-documented crisis in the digital age: **information overload and cognitive fatigue**.

### The Problem (Peer-Reviewed Evidence)

- **22.5% of workers** cite information overload as their #1 stressor (Meyer et al., 2021, *Frontiers in Psychology*)
- **Human cognitive capacity is fixed**, but data creation costs have plummeted → exponential mismatch (Cowhey et al., 2009; Floridi, 2015)
- Information overload causes **cognitive fatigue → anxiety → avoidance behavior** (Ahmad et al., 2023, *Information Processing & Management*)
- **"It's no longer a computational power problem — it's a brainpower problem"** (Floridi, 2015)
- Personal Information Management (PIM) tools are critical for reducing fragmentation and information anxiety (Koltay, 2017; Bawden & Robinson, 2009)

### Why On-Device AI Matters

- **Privacy dilemma**: Cloud AI = powerful but invasive; local tools = safe but dumb (Floridi, 2015)
- **Digital divide**: Information literacy gaps worsen inequality (Ragnedda, 2017)
- **Gemma 4 E2B-it breakthrough**: First ~2GB LLM enabling on-device knowledge management for everyone

### References

1. Arnold, M. et al. (2023). "Information overload: A systematic review of interventions." *Frontiers in Psychology*, 14. [doi:10.3389/fpsyg.2023.1122200](https://doi.org/10.3389/fpsyg.2023.1122200)
2. Ahmad, F. et al. (2023). "Cognitive Overload, Anxiety, Cognitive Fatigue, Avoidance Behavior and Data Literacy in Big Data environments." *Information Processing & Management*, 60(6). [doi:10.1016/j.ipm.2023.103194](https://doi.org/10.1016/j.ipm.2023.103194)
3. Floridi, L. (2015). *The Ethics of Information*. Oxford University Press.
4. Koltay, T. (2017). "Information Overload in a Data-Intensive World." In *Redefining the Role of the Academic Library*.
5. Ragnedda, M. (2017). *The Third Digital Divide: A Weberian Approach to Digital Inequalities*. Routledge.

---

## License

MIT License - see [LICENSE](LICENSE) for details.

---

## Contact

For questions, issues, or contributions, please open an issue on GitHub.

---

### Shutting down

`Ctrl+C` in the terminal, or:

```bash
./scripts/stop_mac.sh
```

All Gemvis processes (backend + llama-server) terminate cleanly.
