# Gemvis

> **🌐 Language:** [🇺🇸 English](README.md) · **🇰🇷 한국어 (current)**

**Privacy-First On-Device Personal Knowledge Graph Assistant**

> Organize less. Remember more.

**Gemvis** = **Gem**ma + Jar**vis** + Vi**sion**

온디바이스 프라이버시 우선 AI 파일 비서. 감시 폴더에 파일을 추가하면 **로컬 LLM**으로 자동 분석하고, 지식그래프 + 임베딩 기반 하이브리드 검색으로 파일을 찾아줍니다.

> 🔒 **100% 로컬 동작** — 파일 내용과 대화가 외부 서버로 전송되지 않습니다.

## 🎥 데모 영상

**[▶️ YouTube 데모 영상 보기 (1:49)](https://www.youtube.com/watch?v=AnukQ1isDCk)** — 파일 분석, 지식그래프, 자연어 검색 소개!

![Gemvis 대시보드 — 전체 파일 현황, 4상태 배지, 지식그래프 노드 분포, 카테고리 집계](docs/images/dashboard-overview-kr.png)

---

## 🚀 빠른 시작 (원클릭)

### Windows
- `scripts\setup_windows.bat` **더블클릭** — 의존성 + llama.cpp + 프론트 빌드
- `scripts\start_windows.bat` **더블클릭** — llama-server + 백엔드 + 브라우저 자동 오픈

PowerShell에서 직접 실행도 가능: `.\scripts\setup_windows.ps1`, `.\scripts\start_windows.ps1`

### macOS / Linux / WSL

```bash
./scripts/setup_mac.sh
./scripts/start_mac.sh
```

브라우저가 `http://localhost:8000` 으로 열립니다. 수동 실행/세부 설정은 아래 [시작하기](#시작하기) 참조.

---

## 📚 문서 (한 파일에서 트리로 전체 파악)

전체 문서 지도는 👉 **[docs/README.md](docs/README.md)** 하나만 열면 됩니다.

핵심 문서 3개 (v2 기준 정답):

- ⭐ [docs/ARCHITECTURE_V2.md](docs/ARCHITECTURE_V2.md) — GemInsight SSoT 아키텍처 + 4-state 머신
- ⭐ [docs/FEATURES_SIDEBAR.md](docs/FEATURES_SIDEBAR.md) — 사이드바 메뉴별 기능 + GemInsight 필드 매핑
- ⭐ [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — 개발 환경 설정 가이드
- [일정 화면·Windows 고정 창 설정](docs/AGENDA_ko.md)
- API 문서 — 서버 실행 후 `http://localhost:8000/docs` (Swagger UI)에서 확인

---

## 주요 기능

- **파일 자동 분석** — 텍스트 / 이미지 / PDF를 로컬 LLM(Gemma 4)이 분류·요약·태깅·엔티티 추출
- **지식그래프** — 파일 ↔ 사람 ↔ 장소 ↔ 프로젝트 ↔ 이벤트 ↔ 날짜 ↔ 태그 관계 자동 구축 (RDF/Turtle)
- **하이브리드 검색** — **SPARQL 구조 쿼리** (정확 매칭 + 관계 탐색) + **임베딩 벡터 유사도** (의미 매칭) 결합
- **Spotlight UI** — `Ctrl+K` 단축키로 어느 화면에서든 즉시 검색창 호출
- **대화형 검색** — "대화로 계속하기" 버튼으로 Spotlight 검색 결과를 Search 탭으로 자동 전환하여 후속 질문 가능
- **그래프 포커싱** — 검색 결과에서 `Ctrl+Alt+V`로 해당 파일을 지식그래프에 하이라이트
- **실시간 감시** — 감시 폴더 변경 감지 시 즉시 분석
- **폴더 열기** — 검색 결과에서 Enter로 OS 파일 탐색기 바로 열기 (Windows/macOS/Linux/WSL2 대응)
- **반응형 UI** — QHD/4K 고해상도 모니터 자동 대응, 모든 해상도에서 좌우 여백 없이 전체 너비 활용

---

## 사용 흐름

```
Ctrl+K  →  "지난주 LLM 관련 회의"  →  AI 답변 + 파일 목록
                                         │
                                    Enter: 폴더 열기
                                    Ctrl+Alt+V: 그래프에서 보기
                                    "대화로 계속하기": Search 탭으로 전환
                                         │
                              지식그래프 하이라이트 화면
                              또는 Search 탭에서 후속 대화
                                         │
                                   ← 검색 (상태 유지)
```

---

## 구조

```
gemvis/
  api.py                # FastAPI 백엔드 + 라이프사이클 (임베딩 모델 워밍업)
  config.py             # 설정 (LLM endpoint, 감시 폴더, 그래프/임베딩 경로)
  analyzer.py           # 파일 분석 (텍스트/이미지/PDF → JSON)
  llm_client.py         # OpenAI 호환 LLM 공용 클라이언트
  knowledge_graph.py    # rdflib 기반 지식그래프 + SPARQL 쿼리 엔진 (TTL/RDF)
  embeddings.py         # 로컬 EmbeddingGemma 검색 벡터 저장소
  watcher.py            # 파일 시스템 감시 (watchdog)
  search.py             # 하이브리드 검색 (LLM 의도 파싱 + KG + 임베딩 재랭킹)

frontend/               # Vite + React + TypeScript
  src/
    App.tsx             # 라우팅 + 사이드바 + 전역 단축키
    Spotlight.tsx       # Ctrl+K 오버레이 검색 UI
    api.ts              # API 클라이언트
    types.ts            # 타입 정의
    pages/
      Dashboard.tsx     # 통계 + 파일 목록
      GraphView.tsx     # 지식그래프 시각화 + 포커스 하이라이트
      Search.tsx        # 채팅 검색 UI
      Settings.tsx      # 설정 + 감시 제어

scripts/
  setup_windows.bat     # Windows 원클릭 설치 (더블클릭)
  setup_windows.ps1     # ... PowerShell 본체
  start_windows.bat     # Windows 원클릭 실행 (더블클릭)
  start_windows.ps1     # ... PowerShell 본체
  setup_mac.sh          # macOS/Linux/WSL 원클릭 설치
  start_mac.sh          # macOS/Linux/WSL 원클릭 실행

run.py                  # 진입점 (uvicorn)
```

---

## 시작하기

### 0. 로컬 LLM 서버 준비

Gemvis는 **OpenAI 호환 엔드포인트**에 연결합니다. `setup.sh` 가 llama.cpp를 자동 설치하고 모델을 다운받지만, 수동 절차는 다음과 같습니다:

**llama.cpp (권장)**
```powershell
# Windows
winget install llama.cpp

# 자동 다운로드 및 실행
llama-server -hf unsloth/gemma-4-E2B-it-GGUF:Q4_K_M -ngl 999 --host 0.0.0.0 --port 8080
```

### 1. 환경 설정

```bash
cp .env.example .env
```

`.env` 예시:
```env
# LLM 엔드포인트 (OpenAI 호환)
LLM_BASE_URL=http://127.0.0.1:8080/v1
LLM_API_KEY=none
LLM_MODEL=unsloth/gemma-4-E2B-it-GGUF:Q4_K_M

# (선택) 감시 폴더 — 기본: ~/gemvis_watch
GEMVIS_WATCH_DIR=/absolute/path/to/watch

# (선택) 그래프/임베딩 저장 경로 — 기본: ~/.gemvis/
GEMVIS_GRAPH_PATH=~/.gemvis/graph.ttl
GEMVIS_EMBEDDINGS_PATH=~/.gemvis/embeddings.npz
```

### 2. 백엔드 의존성 설치

**Python 3.11 권장** (rdflib/pyparsing 호환성):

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

의미 폴더와 벡터 재정렬에는 `google/embeddinggemma-300m`(약 1.3GB)을 사용합니다.
[Gemma 라이선스](https://huggingface.co/google/embeddinggemma-300m)에 동의하고 로컬 인증 후 한 번 내려받으세요.

```bash
venv/bin/hf auth login
venv/bin/python scripts/download_models.py embeddinggemma-300m
```

모델은 `models/embeddinggemma-300m/`, Hugging Face 작업 캐시는 `models/.cache/huggingface/`에 저장됩니다.

> ⚠️ **Python 3.13/3.14는 pyparsing 호환성 문제가 있습니다.** Python 3.11 사용을 강력히 권장합니다.

### 3. 프론트엔드 빌드

```bash
cd frontend
npm install
npm run build
cd ..
```

### 4. 실행

```bash
python run.py
```

`http://localhost:8000`에 접속합니다. EmbeddingGemma는 벡터 작업을 요청할 때만 지연 로딩됩니다.

---

## 사용법

### 파일 추가 → 자동 분석

1. **설정 탭**에서 감시 폴더 지정
2. **감시 시작** 버튼 클릭 or **기존 파일 스캔**으로 일괄 처리
3. 파일이 추가/수정되면 자동으로 분석되어 그래프에 등록됨

### 검색 (Spotlight)

| 단축키 | 동작 |
|--------|------|
| `Ctrl+K` / `Cmd+K` | Spotlight 토글 (이전 검색 상태 유지) |
| `↑` / `↓` | 결과 이동 |
| `Enter` | 선택한 파일의 폴더 열기 (OS 탐색기) |
| `Ctrl+Alt+V` | 해당 파일을 지식그래프에서 하이라이트 |
| `Esc` | 닫기 |

검색 완료 후 **"대화로 계속하기"** 버튼을 클릭하면 Search 탭으로 결과가 전달되어:
- 파일 컨텍스트를 유지하면서 후속 질문 가능
- AI 어시스턴트와 이어서 대화
- 검색 과정에 대한 디버그 정보 확인

### 지식그래프

- 검색에서 `Ctrl+Alt+V`로 진입하면 선택한 노드 + 1-hop 이웃이 강조되고 자동 줌인
- **← 검색** 버튼 또는 `Ctrl+K`로 언제든 Spotlight로 복귀 (쿼리/결과 유지됨)
- **하이라이트 해제** 버튼으로 전체 그래프 보기

---

## 개발 모드

### 프론트엔드 핫 리로드

```bash
# 터미널 1: 백엔드
python run.py

# 터미널 2: 프론트엔드 dev 서버
cd frontend
npm run dev
```

`http://localhost:5173` 접속. API 요청은 자동으로 `:8000`으로 프록시됩니다.

### 로그 모니터링 (필수!)

개발 중 문제 발생 시 **반드시 로그를 확인**하세요:

```bash
# 백엔드 실시간 로그 (에러, API 호출, 파일 처리 상태)
tail -f .gemvis/backend.log

# LLM 서버 로그 (모델 다운로드, 추론 에러)
tail -f .gemvis/llama-server.log

# 둘 다 동시에 보기
tail -f .gemvis/backend.log .gemvis/llama-server.log
```

**주요 확인 사항:**
- `ERROR:` 또는 `Traceback` - Python 에러
- `500 Internal Server Error` - API 에러
- `pyparsing.exceptions.ParseException` - SPARQL 쿼리 에러 (멀티스레드 이슈)
- `Loaded graph with N nodes, M edges` - 그래프 로드 성공
- `File watcher auto-started` - 파일 감시 시작

### API 문서 확인

FastAPI가 **자동 생성**하는 인터랙티브 API 문서:

```bash
# 1. 백엔드 실행
./scripts/start_mac.sh

# 2. 브라우저에서 열기
open http://localhost:8000/docs        # Swagger UI (테스트 가능)
open http://localhost:8000/redoc       # ReDoc (읽기 전용)
open http://localhost:8000/openapi.json # OpenAPI 스펙 (JSON)
```

**Swagger UI 기능:**
- 모든 API 엔드포인트 목록
- Request/Response 스키마 자동 표시
- "Try it out" 버튼으로 직접 테스트
- 예제 값 자동 생성

### 데이터 저장 위치

| 데이터 | 경로 | 설명 |
|-------|------|------|
| 지식그래프 | `~/.gemvis/graph.ttl` | RDF/Turtle 포맷, 모든 노드/엣지 |
| 임베딩 | `~/.gemvis/embeddings.npz` | NumPy 압축 포맷, 벡터 검색용 |
| 이벤트 로그 | `~/.gemvis/events.ttl` | 파일 생성/수정/삭제 이벤트 |
| 백엔드 로그 | `.gemvis/backend.log` | FastAPI 서버 로그 |
| LLM 로그 | `.gemvis/llama-server.log` | llama-server 로그 |

### 데이터 초기화

문제 발생 시 데이터 초기화:

```bash
# 1. 백엔드 중지
./scripts/stop_mac.sh

# 2. 데이터 삭제
rm -rf ~/.gemvis/

# 3. 재시작 (자동으로 빈 그래프 생성)
./scripts/start_mac.sh

# 4. 설정 탭에서 "기존 파일 스캔" 클릭
```

### Python 버전 주의사항

**Python 3.11 권장** (필수!):

| 버전 | 상태 | 비고 |
|------|------|------|
| 3.11 | ✅ 권장 | rdflib/pyparsing 완벽 호환 |
| 3.12 | ⚠️ 주의 | 대부분 작동하나 간헐적 이슈 가능 |
| 3.13/3.14 | ❌ 비권장 | pyparsing 멀티스레드 race condition |

**증상**: `pyparsing.exceptions.ParseException: Expected SelectQuery, found 'ORDER'`

**해결**:
```bash
# Python 3.11 설치
brew install python@3.11

# venv 재생성
rm -rf venv
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 프론트엔드 빌드 후 반영

프론트엔드 코드 수정 후 **반드시 빌드**해야 백엔드에서 반영됩니다:

```bash
cd frontend
npm run build

# 빌드 결과 확인
ls -lh dist/

# 백엔드 재시작 (선택사항, 보통 자동 감지)
# Ctrl+C 후 ./scripts/start_mac.sh
```

### 스크립트 사용법

| 스크립트 | 용도 | 비고 |
|---------|------|------|
| `./scripts/setup_mac.sh` | 원클릭 설치 | 최초 1회 또는 의존성 변경 시 |
| `./scripts/start_mac.sh` | 백엔드 + LLM 서버 시작 | 포그라운드 실행 (Ctrl+C로 종료) |
| `./scripts/stop_mac.sh` | 모든 프로세스 종료 | 터미널 닫아도 실행 중일 때 |

**디버깅 팁:**
```bash
# 프로세스 확인
lsof -ti:8000  # 백엔드 포트 사용 중인 PID
lsof -ti:8080  # LLM 서버 포트 사용 중인 PID

# 강제 종료
./scripts/stop_mac.sh

# 포트 점유 해제 확인
lsof -ti:8000 || echo "포트 8000 비어있음"
```

---

## 검색 아키텍처

Gemvis는 **SPARQL + Embeddings + LLM**의 3-엔진 하이브리드로 검색합니다.

| 엔진 | 역할 | 적합한 쿼리 |
|------|------|------------|
| **SPARQL (지식그래프)** | 구조적·정확 매칭 (뼈대) | "Alice 언급 파일", "2026-03 날짜", "#회의 태그" |
| **Embeddings (벡터)** | 의미적·유사도 매칭 (살) | "행복한 사진", "회의록 분위기", 유사어/오타 |
| **LLM (Gemma 4)** | 자연어 파싱 + 답변 생성 | 의도 분해 / 결과 요약 |

### 쿼리 실행 흐름

```
사용자 질문
"지난달 김과장이랑 간 식당 어디야?"
         ↓
1. 의도 파싱 (LLM 또는 rule-based)
   search_terms: ["김과장"], "2026-03"
   semantic_query: "식당 외식 모임"
         ↓
2. SPARQL (뼈대) ─────┐         ┌────── 3. Embeddings (살)
   이름/요약/카테고리   │         │   2 단계 결과 파일들을
   CONTAINS 필터       │         │   "식당 외식 모임"과의
   매칭 엔티티의       │         │   cosine similarity 정렬
   1-hop 확장          │         │   EmbeddingGemma
   → 후보 20~50개      │         │   → 상위 N개 재정렬
                      ↓         ↓
              파일 우선 + 엔티티 이웃 (최대 50개)
                       ↓
              4. LLM 답변 생성 (Gemma 4)
              "2026-03-15에 홍대 스시오마카세였어요.
               관련 파일: receipt_20250315.pdf"
```

### 저장 구조

| 데이터 | 포맷 | 경로 | 접근 방식 |
|-------|------|------|---------|
| 지식그래프 | RDF/Turtle | `~/.gemvis/graph.ttl` | **SPARQL** (rdflib) |
| 임베딩 | numpy .npz | `~/.gemvis/embeddings.npz` | **cosine similarity** |

---

## 지원 파일 형식

| 카테고리 | 확장자 | 분석 방식 |
|---------|--------|---------|
| **텍스트** | `.txt` `.md` `.csv` `.json` `.log` | LLM에 내용 직접 전달 (최대 10000자) |
| **이미지** | `.png` `.jpg` `.jpeg` `.gif` `.webp` `.bmp` | base64 data URL로 LLM에 전달 (멀티모달) |
| **문서** | `.pdf` | `pypdf`로 텍스트 추출 → LLM 전달 |

---

## API

### 대시보드 & 그래프

| Method | Endpoint                                                       | 설명                           |
|--------|----------------------------------------------------------------|--------------------------------|
| GET    | `/api/dashboard?page=1&limit=50&sort_by=added_at&order=desc`  | 통계 + 파일 목록 (페이지네이션, 정렬) |
| GET    | `/api/graph/data`                                              | 노드/엣지 JSON (그래프 시각화용)       |
| DELETE | `/api/graph`                                                   | 그래프 초기화 (임베딩 포함)            |

### 검색

| Method | Endpoint       | 설명                                    |
|--------|----------------|----------------------------------------|
| POST   | `/api/search`  | 자연어 질의 (하이브리드: SPARQL + 임베딩 + LLM) |

### 파일 감시

| Method | Endpoint                    | 설명                                           |
|--------|-----------------------------|-----------------------------------------------|
| POST   | `/api/watcher/start`        | 실시간 감시 시작                                   |
| POST   | `/api/watcher/stop`         | 감시 중지                                        |
| GET    | `/api/watcher/status`       | 감시 상태 (running, watch_dirs, processed_count) |
| POST   | `/api/watcher/scan`         | 기존 파일 일괄 스캔 (백그라운드)                        |
| GET    | `/api/watcher/progress`     | 스캔 진행률 (status, total, processed, current_file, eta) |
| POST   | `/api/watcher/scan/pause`   | 스캔 일시정지                                      |
| POST   | `/api/watcher/scan/resume`  | 스캔 재개                                        |
| GET    | `/api/watcher/files`        | 감시 중인 파일 목록 (분석 여부 포함)                     |

### 설정

| Method | Endpoint         | 설명                              |
|--------|------------------|---------------------------------|
| POST   | `/api/config`    | 설정 저장 (api_key, watch_dirs)    |
| GET    | `/api/schedule`  | 업무 스케줄 조회 (요일별 work hours)     |
| POST   | `/api/schedule`  | 업무 스케줄 저장                      |

### 요약 (Summary)

| Method | Endpoint                                              | 설명                                   |
|--------|-------------------------------------------------------|---------------------------------------|
| GET    | `/api/summary?date_from=2026-05-01&date_to=2026-05-31` | 기간별 요약 목록                           |
| GET    | `/api/summary/{date}`                                 | 특정 날짜의 work/personal 요약            |
| POST   | `/api/summary/{date}/{period}`                        | 요약 생성 (period: work \| personal)     |
| DELETE | `/api/summary/{date}/{period}`                        | 요약 삭제                               |

### 인사이트 (GemInsight)

| Method | Endpoint                                  | 설명                                   |
|--------|-------------------------------------------|---------------------------------------|
| GET    | `/api/insights?limit=100`                 | 전체 인사이트 목록 (category, summary, tags) |
| GET    | `/api/insight/{file_path}`                | 파일 인사이트 상세 (entities, relations 포함) |
| POST   | `/api/insight/{file_path}/regenerate`     | 인사이트 재생성                           |

### 파일 작업

| Method | Endpoint                | 설명                                          |
|--------|-------------------------|----------------------------------------------|
| POST   | `/api/file/open-folder` | OS 탐색기에서 파일 폴더 열기 (Windows/macOS/Linux/WSL2) |
| GET    | `/api/semantic-folders` | EmbeddingGemma 인덱싱·클러스터링·스냅샷 상태 조회 |
| POST   | `/api/semantic-folders/index` | 완료 파일을 청킹·임베딩·클러스터링 |
| POST   | `/api/semantic-folders/materialize` | 버전형 심볼릭 링크 폴더 스냅샷 생성 |

---

## 기술 스택

### 백엔드
- **웹**: FastAPI + uvicorn
- **지식그래프**: rdflib + SPARQL (`~/.gemvis/graph.ttl`)
- **임베딩**: Sentence Transformers 기반 `google/embeddinggemma-300m` (768차원, 100개 이상 언어)
- **LLM 클라이언트**: `openai` SDK (OpenAI 호환 엔드포인트)
- **PDF**: `pypdf` · **파일 감시**: `watchdog`

### 프론트엔드
- Vite + React 19 + TypeScript
- react-router-dom · react-force-graph-2d · react-markdown · @fullcalendar

### LLM 모델
- **gemma-4-E2B-it Q4_K_M** (~2GB GGUF) 기본
- llama.cpp / llama-server 서빙
- 멀티모달(이미지) 지원

### 저장 경로 (기본값)
| 데이터 | 경로 |
|-------|------|
| 지식그래프 | `~/.gemvis/graph.ttl` |
| 임베딩 | `~/.gemvis/embeddings.npz` |
| 임베딩 모델 | `models/embeddinggemma-300m/` |
| Hugging Face 작업 캐시 | `models/.cache/huggingface/` |

---

## 지원 OS

| OS | 상태 |
|-----|------|
| Windows 10/11 | ✅ (주 타겟) |
| macOS | ✅ (Finder 연동 `open -R`) |
| Linux (Ubuntu 등) | ✅ (`xdg-open` 필요) |
| WSL2 | ✅ (`\\wsl.localhost\<distro>\...` UNC로 Windows 탐색기 연동) |

---

## 라이선스

MIT License - 자세한 내용은 [LICENSE](LICENSE) 참조

---

## 문의

질문, 이슈, 기여는 GitHub 이슈로 남겨주세요.

---

### 종료하기

터미널에서 Ctrl+C를 누르거나:

```bash
./scripts/stop_mac.sh
```

모든 Gemvis 프로세스(백엔드, llama-server)가 종료됩니다.
