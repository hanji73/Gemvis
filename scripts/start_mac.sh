#!/usr/bin/env bash
# Gemvis local runner — resolve llama.cpp, choose a hardware profile, then start the app.
#
# Usage:
#   ./scripts/start_mac.sh
#   ./scripts/start_mac.sh --no-browser
#   ./scripts/start_mac.sh --diagnose

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"
cd "$ROOT"

fail() {
    echo "❌ $*" >&2
    exit 1
}

have() {
    command -v "$1" >/dev/null 2>&1
}

is_wsl() {
    [ "$PLATFORM" = "linux" ] && grep -qi microsoft /proc/version 2>/dev/null
}

absolute_path() {
    local path="$1"
    case "$path" in
        "~") path="$HOME" ;;
        "~/"*) path="$HOME/${path#\~/}" ;;
        /*) ;;
        *) path="$ROOT/$path" ;;
    esac
    printf '%s\n' "$path"
}

port_pids() {
    local port="$1"
    if have lsof; then
        lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true
    elif have ss; then
        ss -ltnp "sport = :$port" 2>/dev/null \
            | sed -n 's/.*pid=\([0-9][0-9]*\).*/\1/p' \
            | sort -u
    fi
}

case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) PLATFORM="windows" ;;
    Darwin*)              PLATFORM="macos" ;;
    Linux*)               PLATFORM="linux" ;;
    *)                    PLATFORM="unknown" ;;
esac

OPEN_BROWSER=1
DIAGNOSE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --no-browser) OPEN_BROWSER=0; shift ;;
        --diagnose)   DIAGNOSE=1; shift ;;
        -h|--help)
            sed -n '2,8p' "$0"
            exit 0
            ;;
        *) fail "알 수 없는 옵션: $1" ;;
    esac
done

# .env contains project defaults. Explicit runtime-only overrides such as
# LLM_MODEL_PATH and LLAMA_SERVER_BIN remain available when they are not in it.
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

LLAMA_PORT="${LLAMA_PORT:-8080}"
BACKEND_PORT="$(python3 scripts/server_port.py)"
LLM_MODEL="${LLM_MODEL:-unsloth/gemma-4-E2B-it-GGUF:Q4_K_M}"
LLAMA_START_TIMEOUT="${LLAMA_START_TIMEOUT:-}"
BACKEND_START_TIMEOUT="${BACKEND_START_TIMEOUT:-60}"

mkdir -p .gemvis

resolve_llama_server() {
    local candidate=""

    if [ -n "${LLAMA_SERVER_BIN:-}" ]; then
        candidate="$(absolute_path "$LLAMA_SERVER_BIN")"
        [ -x "$candidate" ] \
            || fail "LLAMA_SERVER_BIN 실행 파일을 찾을 수 없음: $candidate"
        printf '%s\n' "$candidate"
        return
    fi

    for candidate in \
        "$ROOT/third_party/llama.cpp/build/bin/llama-server" \
        "$ROOT/third_party/llama.cpp/build/bin/Release/llama-server" \
        "$ROOT/third_party/llama.cpp/build/bin/llama-server.exe"; do
        if [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return
        fi
    done

    if have llama-server; then
        command -v llama-server
        return
    fi

    fail "llama-server를 찾을 수 없음. bash ./scripts/setup_mac.sh --build-llama 실행 필요"
}

resolve_model() {
    local candidate=""

    if [ -n "${LLM_MODEL_PATH:-}" ]; then
        candidate="$(absolute_path "$LLM_MODEL_PATH")"
        [ -f "$candidate" ] \
            || fail "LLM_MODEL_PATH 파일을 찾을 수 없음: $candidate"
        MODEL_SOURCE="local"
        MODEL_PATH="$candidate"
        return
    fi

    candidate="$ROOT/models/gemma-4-e2b/gemma-4-E2B-it-Q4_K_M.gguf"
    if [ -f "$candidate" ]; then
        MODEL_SOURCE="local"
        MODEL_PATH="$candidate"
        return
    fi

    if [ -d "$ROOT/models" ]; then
        candidate="$(find "$ROOT/models" -type f -iname '*Q4_K_M.gguf' ! -iname 'mmproj*' -print -quit 2>/dev/null || true)"
        if [ -z "$candidate" ]; then
            candidate="$(find "$ROOT/models" -type f -iname '*.gguf' ! -iname 'mmproj*' -print -quit 2>/dev/null || true)"
        fi
    fi

    if [ -n "$candidate" ] && [ -f "$candidate" ]; then
        MODEL_SOURCE="local"
        MODEL_PATH="$candidate"
    else
        MODEL_SOURCE="huggingface"
        MODEL_PATH=""
        HF_HOME="${HF_HOME:-$ROOT/models/.cache/huggingface}"
        mkdir -p "$HF_HOME" \
            || fail "Hugging Face cache 디렉터리를 만들 수 없음: $HF_HOME"
        [ -w "$HF_HOME" ] \
            || fail "Hugging Face cache에 쓸 수 없음: $HF_HOME"
        export HF_HOME
    fi
}

resolve_mmproj() {
    local candidate=""

    if [ -n "${LLM_MMPROJ_PATH:-}" ]; then
        candidate="$(absolute_path "$LLM_MMPROJ_PATH")"
        [ -f "$candidate" ] \
            || fail "LLM_MMPROJ_PATH 파일을 찾을 수 없음: $candidate"
        MMPROJ_PATH="$candidate"
        VISION_MODE="enabled"
        return
    fi

    if [ "$MODEL_SOURCE" = "local" ]; then
        candidate="$(find "$(dirname "$MODEL_PATH")" -maxdepth 1 -type f -iname 'mmproj*.gguf' -print -quit 2>/dev/null || true)"
    fi

    if [ -n "$candidate" ] && [ -f "$candidate" ]; then
        MMPROJ_PATH="$candidate"
        VISION_MODE="enabled"
    else
        MMPROJ_PATH=""
        VISION_MODE="text-only"
    fi
}

detect_backend() {
    local requested="${GEMVIS_GPU_BACKEND:-auto}"
    local version_output=""
    local bin_dir=""

    case "$requested" in
        cpu|cuda|metal|vulkan)
            printf '%s\n' "$requested"
            return
            ;;
        auto) ;;
        *) fail "지원하지 않는 GEMVIS_GPU_BACKEND: $requested (auto|cpu|cuda|metal|vulkan)" ;;
    esac

    version_output="$("$LLAMA_SERVER_RESOLVED" --version 2>&1 || true)"
    bin_dir="$(dirname "$LLAMA_SERVER_RESOLVED")"

    if have nvidia-smi \
        && nvidia-smi -L >/dev/null 2>&1 \
        && { printf '%s' "$version_output" | grep -qi cuda \
            || [ -f "$bin_dir/libggml-cuda.so" ] \
            || [ -f "$bin_dir/ggml-cuda.dll" ]; }; then
        printf '%s\n' "cuda"
    elif printf '%s' "$version_output" | grep -qi metal \
        || [ -f "$bin_dir/libggml-metal.dylib" ]; then
        printf '%s\n' "metal"
    elif printf '%s' "$version_output" | grep -qi vulkan \
        || [ -f "$bin_dir/libggml-vulkan.so" ]; then
        printf '%s\n' "vulkan"
    else
        printf '%s\n' "cpu"
    fi
}

default_context_size() {
    local memory_mb=""

    case "$RUNTIME_BACKEND" in
        cuda)
            memory_mb="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d '[:space:]' || true)"
            if [ -n "$memory_mb" ] && [ "$memory_mb" -ge 24576 ] 2>/dev/null; then
                printf '%s\n' "16384"
            elif [ -n "$memory_mb" ] && [ "$memory_mb" -ge 12288 ] 2>/dev/null; then
                printf '%s\n' "8192"
            else
                printf '%s\n' "4096"
            fi
            ;;
        metal)
            printf '%s\n' "8192"
            ;;
        *)
            printf '%s\n' "4096"
            ;;
    esac
}

LLAMA_SERVER_RESOLVED="$(resolve_llama_server)"
MODEL_SOURCE=""
MODEL_PATH=""
MMPROJ_PATH=""
VISION_MODE="text-only"
resolve_model
resolve_mmproj
RUNTIME_BACKEND="$(detect_backend)"
LLAMA_CTX_SIZE="${LLAMA_CTX_SIZE:-$(default_context_size)}"
if [ -n "${LLAMA_PARALLEL:-}" ]; then
    :
elif [ "$RUNTIME_BACKEND" = "cpu" ]; then
    LLAMA_PARALLEL=1
else
    LLAMA_PARALLEL=2
fi

case "$LLAMA_CTX_SIZE" in
    ''|*[!0-9]*) fail "LLAMA_CTX_SIZE는 양의 정수여야 함: $LLAMA_CTX_SIZE" ;;
esac
case "$LLAMA_PARALLEL" in
    ''|*[!0-9]*) fail "LLAMA_PARALLEL은 양의 정수여야 함: $LLAMA_PARALLEL" ;;
esac
[ "$LLAMA_CTX_SIZE" -gt 0 ] || fail "LLAMA_CTX_SIZE는 양의 정수여야 함"
[ "$LLAMA_PARALLEL" -gt 0 ] || fail "LLAMA_PARALLEL은 양의 정수여야 함"

if [ "$DIAGNOSE" -eq 1 ]; then
    echo "runtime.platform=$PLATFORM"
    if is_wsl; then echo "runtime.wsl=true"; else echo "runtime.wsl=false"; fi
    echo "runtime.llama_server=$LLAMA_SERVER_RESOLVED"
    echo "runtime.model_source=$MODEL_SOURCE"
    if [ "$MODEL_SOURCE" = "local" ]; then
        echo "runtime.model_path=$MODEL_PATH"
    else
        echo "runtime.model_id=$LLM_MODEL"
        echo "runtime.hf_home=$HF_HOME"
    fi
    echo "runtime.backend=$RUNTIME_BACKEND"
    echo "runtime.context=$LLAMA_CTX_SIZE"
    echo "runtime.parallel=$LLAMA_PARALLEL"
    echo "runtime.vision=$VISION_MODE"
    if [ -n "$MMPROJ_PATH" ]; then
        echo "runtime.mmproj=$MMPROJ_PATH"
    fi
    exit 0
fi

LLAMA_PID=""
BACKEND_PID=""
LLAMA_STARTED=0
BACKEND_STARTED=0
CLEANED_UP=0

cleanup() {
    [ "$CLEANED_UP" -eq 0 ] || return
    CLEANED_UP=1
    echo ""
    echo "🛑 Gemvis 종료 처리"
    if [ "$BACKEND_STARTED" -eq 1 ] && [ -n "$BACKEND_PID" ]; then
        kill "$BACKEND_PID" 2>/dev/null || true
        rm -f .gemvis/backend.pid
    fi
    if [ "$LLAMA_STARTED" -eq 1 ] && [ -n "$LLAMA_PID" ]; then
        kill "$LLAMA_PID" 2>/dev/null || true
        rm -f .gemvis/llama-server.pid
    fi
}
trap cleanup EXIT INT TERM

llama_ready() {
    curl -sf "http://127.0.0.1:${LLAMA_PORT}/health" >/dev/null 2>&1 \
        || curl -sf "http://127.0.0.1:${LLAMA_PORT}/v1/models" >/dev/null 2>&1
}

backend_ready() {
    curl -sf "http://127.0.0.1:${BACKEND_PORT}/" >/dev/null 2>&1
}

backend_is_gemvis() {
    curl -sf "http://127.0.0.1:${BACKEND_PORT}/openapi.json" 2>/dev/null \
        | grep -q '"title":"Gemvis"'
}

wait_for_process() {
    local label="$1"
    local pid="$2"
    local timeout="$3"
    local log_file="$4"
    local check_function="$5"
    local elapsed=0

    while [ "$elapsed" -lt "$timeout" ]; do
        if "$check_function"; then
            echo "      OK (${elapsed}s)"
            return
        fi
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "❌ $label 비정상 종료. 최근 로그:" >&2
            tail -40 "$log_file" >&2 || true
            exit 1
        fi
        sleep 1
        elapsed=$((elapsed + 1))
    done

    echo "❌ $label 준비 시간 초과 (${timeout}s). 최근 로그:" >&2
    tail -40 "$log_file" >&2 || true
    exit 1
}

echo "[runtime] backend=$RUNTIME_BACKEND, ctx=$LLAMA_CTX_SIZE, parallel=$LLAMA_PARALLEL, vision=$VISION_MODE"
if [ "$MODEL_SOURCE" = "local" ]; then
    echo "[runtime] model=$MODEL_PATH"
else
    echo "[runtime] model=$LLM_MODEL (cache=$HF_HOME)"
fi

# ----------- 1. llama-server -----------
if llama_ready; then
    echo "[1/3] llama-server 이미 실행 중 (port $LLAMA_PORT)"
elif [ -n "$(port_pids "$LLAMA_PORT")" ]; then
    fail "port $LLAMA_PORT가 다른 프로세스에 사용 중 (PID: $(port_pids "$LLAMA_PORT" | tr '\n' ' '))"
else
    LLAMA_ARGS=(
        --host 127.0.0.1
        --port "$LLAMA_PORT"
        --ctx-size "$LLAMA_CTX_SIZE"
        --parallel "$LLAMA_PARALLEL"
        --jinja
        --alias "$LLM_MODEL"
    )

    if [ "$MODEL_SOURCE" = "local" ]; then
        LLAMA_ARGS=(-m "$MODEL_PATH" "${LLAMA_ARGS[@]}")
    else
        LLAMA_ARGS=(-hf "$LLM_MODEL" "${LLAMA_ARGS[@]}")
    fi

    if [ "$RUNTIME_BACKEND" != "cpu" ]; then
        LLAMA_ARGS+=(--n-gpu-layers 999)
    else
        LLAMA_ARGS+=(--n-gpu-layers 0)
    fi

    if [ -n "$MMPROJ_PATH" ]; then
        LLAMA_ARGS+=(--mmproj "$MMPROJ_PATH")
    fi

    LLAMA_HELP="$("$LLAMA_SERVER_RESOLVED" --help 2>&1 || true)"
    if printf '%s' "$LLAMA_HELP" | grep -q -- '--cache-ram'; then
        LLAMA_ARGS+=(--cache-ram "${LLAMA_CACHE_RAM_MB:-512}")
    fi
    if [ "$RUNTIME_BACKEND" != "cpu" ] \
        && printf '%s' "$LLAMA_HELP" | grep -q -- '--fit'; then
        LLAMA_ARGS+=(--fit on)
    fi

    if [ -z "$LLAMA_START_TIMEOUT" ]; then
        if [ "$MODEL_SOURCE" = "huggingface" ]; then
            LLAMA_START_TIMEOUT=600
        else
            LLAMA_START_TIMEOUT=120
        fi
    fi

    echo "[1/3] llama-server 기동 (port $LLAMA_PORT)"
    "$LLAMA_SERVER_RESOLVED" "${LLAMA_ARGS[@]}" \
        > .gemvis/llama-server.log 2>&1 &
    LLAMA_PID=$!
    LLAMA_STARTED=1
    echo "$LLAMA_PID" > .gemvis/llama-server.pid
    echo "      준비 대기 (최대 ${LLAMA_START_TIMEOUT}초)..."
    wait_for_process "llama-server" "$LLAMA_PID" "$LLAMA_START_TIMEOUT" \
        .gemvis/llama-server.log llama_ready
fi

# ----------- 2. backend -----------
if backend_is_gemvis; then
    echo "[2/3] Gemvis 백엔드 이미 실행 중 (port $BACKEND_PORT)"
elif [ -n "$(port_pids "$BACKEND_PORT")" ]; then
    fail "port $BACKEND_PORT가 다른 프로세스에 사용 중 (PID: $(port_pids "$BACKEND_PORT" | tr '\n' ' '))"
else
    case "$PLATFORM" in
        windows)
            [ -f venv/Scripts/activate ] || fail "venv 없음. setup_mac.sh 먼저 실행"
            # shellcheck disable=SC1091
            source venv/Scripts/activate
            ;;
        *)
            [ -f venv/bin/activate ] || fail "venv 없음. setup_mac.sh 먼저 실행"
            # shellcheck disable=SC1091
            source venv/bin/activate
            ;;
    esac

    echo "[2/3] 백엔드 기동 (port $BACKEND_PORT)"
    BACKEND_PORT="$BACKEND_PORT" python run.py > .gemvis/backend.log 2>&1 &
    BACKEND_PID=$!
    BACKEND_STARTED=1
    echo "$BACKEND_PID" > .gemvis/backend.pid
    echo "      준비 대기 (최대 ${BACKEND_START_TIMEOUT}초)..."
    wait_for_process "백엔드" "$BACKEND_PID" "$BACKEND_START_TIMEOUT" \
        .gemvis/backend.log backend_ready
fi

# ----------- 3. browser -----------
URL="http://localhost:${BACKEND_PORT}"
if [ "$OPEN_BROWSER" -eq 1 ]; then
    echo "[3/3] 브라우저 열기: $URL"
    case "$PLATFORM" in
        windows) cmd.exe /c start "" "$URL" >/dev/null 2>&1 || true ;;
        macos)   open "$URL" >/dev/null 2>&1 || true ;;
        linux)
            if is_wsl && have wslview; then
                wslview "$URL" >/dev/null 2>&1 || true
            elif have xdg-open; then
                xdg-open "$URL" >/dev/null 2>&1 || true
            fi
            ;;
    esac
else
    echo "[3/3] 브라우저 자동 오픈 스킵 ($URL)"
fi

cat <<EOF

═══════════════════════════════════════════════════
🚀  Gemvis 실행 중
═══════════════════════════════════════════════════
   접속:        $URL
   LLM:         $RUNTIME_BACKEND / ctx $LLAMA_CTX_SIZE / parallel $LLAMA_PARALLEL
   종료:        Ctrl+C 또는 ./scripts/stop_mac.sh
   백엔드 로그: tail -f .gemvis/backend.log
   LLM 로그:    tail -f .gemvis/llama-server.log

EOF

if [ "$BACKEND_STARTED" -eq 1 ]; then
    while kill -0 "$BACKEND_PID" 2>/dev/null; do sleep 1; done
elif [ "$LLAMA_STARTED" -eq 1 ]; then
    while kill -0 "$LLAMA_PID" 2>/dev/null; do sleep 1; done
fi
