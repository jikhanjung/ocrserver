# OCR Server — 서비스 엔드포인트 가이드

모든 서비스는 nginx 리버스 프록시를 통해 단일 포트(`8080`)로 노출된다.

**Base URL**: `http://<host>:8080`

---

## 다른 컴퓨터에서 접속하기

이 문서의 예시는 모두 `http://localhost:8080`으로 적혀 있다. 서버가 아닌 다른
컴퓨터에서 호출할 때는 `localhost`를 서버 주소로 바꾸면 되고, 나머지는 동일하다.

| 항목 | 값 |
|---|---|
| 서버 주소 | `http://172.16.112.150:8080` (호스트명 `jikhanserver`) |
| 접근 범위 | KOPRI 내부망에서만 접근 가능. 외부 인터넷·VPN 없이 외부에서는 접속 불가 |
| 인증 | 없음. 내부망 신뢰 기반이므로 API 키/로그인 절차가 없다 |
| 프로토콜 | HTTP (TLS 없음) |
| 업로드 상한 | PDF 1개당 **1 GiB** (nginx `client_max_body_size 1100m`, 12-30) |
| 식별자 | `client_id`(form) 또는 `X-Client-ID` 헤더 — **호출 주체별로 서로 다른 고정값**을 쓸 것. dedup 단위이자 GPU 슬롯 공평 분배 단위 (`WRAPPER_API.md` → 클라이언트 간 공평 분배) |

```bash
# 연결 확인 — 200 + JSON이 오면 도달한 것
curl -s http://172.16.112.150:8080/api/stats

# 예시 스크립트를 그대로 쓰려면 BASE 하나만 바꾸면 된다
BASE=http://172.16.112.150:8080
curl -s -X POST $BASE/ocr -F "file=@doc.pdf" -F "client_id=myapp"
```

주의할 점:

- 서버는 실험 장비(RTX 8000 ×2)라서 재부팅·모드 전환(`OCR 2 GPU` ↔ `OCR + LLM`)이
  가끔 있다. 연결이 거부되면 잠시 후 재시도하고, 상태는 `/api/services`나 브라우저로
  `http://172.16.112.150:8080/status`를 열어 확인한다.
- `/llm/*` 엔드포인트는 `OCR + LLM` 모드일 때만 살아 있다 (`/api/stats`의 `mode` 참조).
- IP는 고정 할당이다. 바뀌면 이 표와 `WRAPPER_API.md` 상단 주소를 함께 갱신할 것.

---

## 서비스 구성도

```
클라이언트
    │
    ▼ :8080
┌─────────┐
│  nginx  │  경로 기반 라우팅
└────┬────┘
     │
     ├─ /ocr, /api/, /          → wrapper (FastAPI, Job 관리)
     ├─ /llm/                   → llmwrapper → llm (llama.cpp, Qwen4-35B-A3B)
     ├─ /embed/                 → embed (vLLM pooling, Qwen3-Embedding-4B)
     └─ /health, /v1/*          → chandra-a (vLLM, Chandra OCR)
```

---

## 1. OCR — PDF 처리 (Wrapper API)

PDF를 통째로 보내면 비동기로 처리해 결과를 반환한다.  
자세한 명세는 [`WRAPPER_API.md`](./WRAPPER_API.md) 참조.

### 주요 엔드포인트

| Method | Path | 설명 |
|---|---|---|
| `POST` | `/ocr` | PDF 제출, job_id 즉시 반환 (`force=true`로 dedup 우회, `total_pages` 힌트 가능) |
| `GET` | `/ocr/{job_id}` | Job 상태 및 전체 결과 조회 |
| `GET` | `/ocr` | 전체 Job 목록 조회 (`?client_id=...` 필터) |
| `GET` | `/api/stats` | Job 카운트 + OCR backend capacity (`mode`, `recommended_concurrency`) |
| `GET` | `/api/services` | 백엔드별 헬스 + capacity 상세 |
| `GET` | `/` | 웹 대시보드 |

### 빠른 사용법

```bash
# PDF 제출 (client_id는 form 또는 X-Client-ID 헤더로 전달 가능, 둘 다 선택사항)
JOB=$(curl -s -X POST http://localhost:8080/ocr \
  -F "file=@paper.pdf" \
  -F "client_id=papermeister" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['job_id'])")
echo "job_id: $JOB"

# 완료 대기 (폴링)
while true; do
  STATUS=$(curl -s http://localhost:8080/ocr/$JOB \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['status'], d['done_pages'], '/', d['total_pages'])")
  echo "$STATUS"
  [[ "$STATUS" == done* || "$STATUS" == failed* ]] && break
  sleep 10
done

# 결과 텍스트 추출
curl -s http://localhost:8080/ocr/$JOB \
  | python3 -c "
import sys, json
pages = json.load(sys.stdin)['pages']
for p in pages:
    if p and p['status'] == 'ok':
        print(f'--- p.{p[\"page\"]+1} ---')
        print(p['markdown'])
"
```

### Python 클라이언트 예시

```python
import time, requests

BASE = "http://localhost:8080"

def ocr_pdf(path: str) -> list[dict]:
    with open(path, "rb") as f:
        job_id = requests.post(f"{BASE}/ocr", files={"file": f}).json()["job_id"]

    while True:
        job = requests.get(f"{BASE}/ocr/{job_id}").json()
        print(f"[{job['status']}] {job['done_pages']}/{job['total_pages']}")
        if job["status"] in ("done", "done_with_errors", "failed"):
            return job["pages"]
        time.sleep(10)

pages = ocr_pdf("paper.pdf")
text = "\n".join(p["markdown"] for p in pages if p and p["status"] == "ok")
```

### 큐 깊이 자동 조정 (mode-aware)

`/api/stats`는 in-flight 페이지 권장값을 두 개 준다. `recommended_concurrency`는 **호출자 몫**(서버 모드 `2ocr` 12 / `llm+ocr` 6을 활성 클라이언트 수로 나눈 값), `recommended_concurrency_new_client`는 **새로 합류하는 클라이언트가 받을 값**. `?client_id=myapp`으로 자신을 밝히면 둘이 같아지고 그 값이 정확한 몫이다. 밝히지 않았고 아직 제출 전이면 `_new_client` 쪽을 쓴다. 이 값에 맞추면 모드 전환이나 다른 클라이언트 합류 시 별도 설정 없이 자동 추종.

```python
stats = requests.get("http://localhost:8080/api/stats", params={"client_id": "myapp"}).json()
# {"mode": "2ocr", "recommended_concurrency": 6, "recommended_concurrency_new_client": 6,
#  "client_id": "myapp", "active_clients": 1, ...}   ← 다른 클라이언트 하나가 돌고 있으면 내 몫은 6
target_inflight = stats["recommended_concurrency"]
# 큐에 target_inflight 미만 남으면 추가 PDF 제출
```

자세한 mode 라벨 종류와 각 필드 의미는 [`WRAPPER_API.md`](./WRAPPER_API.md#get-apistats) 참조.

---

## 2. LLM — Qwen4-35B-A3B 범용 언어 모델

OpenAI 호환 API. 경로 `/llm/` 이하가 llmwrapper(요청 기록) → llama.cpp `llama-server`(`llm:8000/`)로 라우팅된다 (devlog 063).

- **모델명**: 요청은 `qwen` (`--alias`). 응답의 `model` 은 실제로 서빙 중인 모델(`Qwen4-35B-A3B-Q4_K_M`)로 바뀌어 온다 — OpenAI 가 별칭을 날짜 붙은 id 로 돌려주는 것과 같은 방식 (0.3.20, `.env LLM_REPORT_MODEL=0` 이면 끔). `/api/services` 의 `_meta.llm_model` 도 같은 이름
- **컨텍스트**: 요청당 **131,072 토큰**(입력 + 출력) × 2 슬롯 = 동시에 2건 (`.env LLM_CTX=262144` / `LLM_PARALLEL=2`, devlog 066). 3번째 요청부터는 슬롯이 빌 때까지 기다린다
  - 모델 자체 한계는 1M. llama.cpp 는 `LLM_CTX` 를 슬롯 수로 나눠 쓴다
  - 프롬프트 캐시: 같은 앞부분(시스템 프롬프트·도구 정의·지난 대화)을 다시 보내면 앞부분을 가장 많이 공유하는 슬롯에 붙어 그 부분은 다시 계산하지 않는다 (llama.cpp 기본값 그대로)
  - 긴 입력은 읽는 데 시간이 든다: 10만 토큰 입력 ≈ 160초 (약 620 토큰/초), 출력은 약 55–90 토큰/초
  - 시간 초과: nginx `/llm/` 과 llmwrapper(스트리밍 아님) 모두 **1,800초** (0.3.23, devlog 067). 줄 서서 기다리는 시간도 여기에 들어간다. 스트리밍은 llmwrapper 쪽 제한이 없고, 토큰 사이 간격만 1,800초 안이면 된다
- **이미지 입력**: 된다 (`--mmproj`, devlog 066). OpenAI 방식 `{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}}` 를 `content` 배열에 넣는다
  - 1600×1200 이미지 ≈ 1,900 토큰. 요청 본문은 32MB 까지 (nginx)
  - 요청 기록(`llmserver.db`)에는 base64 대신 `<N chars omitted>` 만 남는다
- **도구 호출**: OpenAI 방식 `tools` / `tool_calls` 가 된다 (`--jinja`)
- **샘플링 기본값**: 요청에 안 넣으면 thinking 모드 권장값(`temperature 1.0`, `top_p 0.95`, `top_k 20`, `min_p 0.05`). Qwen 의 non-thinking 권장값은 `temperature 0.7`, `top_p 0.8`, `top_k 20`, `min_p 0`, `presence_penalty 1.5` — thinking 을 끌 때는 요청에 직접 넣는다
- **thinking**: Qwen4 는 기본이 thinking 이다. 끄려면 `chat_template_kwargs: {"enable_thinking": false}`; 생각은 `reasoning_content` 로 따로 온다
- **JSON 스키마 자동 추가**: 참고문헌 파싱 / 서지 메타 / 참고문헌 중복 제거 프롬프트(첫 줄로 식별)에 thinking off 요청이면 llmwrapper 가 `response_format` json_schema 를 붙인다. 요청에 `response_format` 이나 `tools` 가 있으면 그대로 둔다 (0.3.22, `wrapper/llm_schemas.py`, `.env LLM_JSON_SCHEMA=0` 이면 끔)
- **GPU**: GPU 1 (LLM 모드 시)

### 주요 엔드포인트

| Method | Path | 설명 |
|---|---|---|
| `GET` | `/llm/health` | 헬스체크 |
| `GET` | `/llm/v1/models` | 사용 가능한 모델 목록 |
| `POST` | `/llm/v1/chat/completions` | 채팅 완성 |
| `POST` | `/llm/v1/completions` | 텍스트 완성 |

### 채팅 완성 (chat/completions)

```bash
curl -X POST http://localhost:8080/llm/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen",
    "messages": [
      {"role": "system", "content": "당신은 논문을 분석하는 전문가입니다."},
      {"role": "user", "content": "다음 초록을 세 문장으로 요약해 줘: ..."}
    ],
    "max_tokens": 1024,
    "temperature": 0.1,
    "chat_template_kwargs": {"enable_thinking": false}
  }'
```

- `model`: 항상 `"qwen"` 을 보낸다 (별칭).
- `chat_template_kwargs.enable_thinking`: 빠른 답이 필요하면 `false`. 빼면 thinking 이 켜진다 (아래 참조).
- `stream: true` 면 SSE 스트리밍 (아래 참조).
- 인증 없음. OpenAI SDK 는 `api_key` 에 아무 값이나 넣는다.

응답:
```json
{
  "id": "chatcmpl-xxx",
  "object": "chat.completion",
  "model": "Qwen4-35B-A3B-Q4_K_M",
  "choices": [{
    "index": 0,
    "finish_reason": "stop",
    "message": {
      "role": "assistant",
      "content": "답변 본문",
      "reasoning_content": "(thinking 을 켰을 때만) 생각한 내용"
    }
  }],
  "usage": {"prompt_tokens": 42, "completion_tokens": 39, "total_tokens": 81}
}
```

- 답은 `choices[0].message.content`.
- `model` 에는 실제로 응답한 모델명이 온다 (요청의 `qwen` 이 아님).
- `finish_reason` 이 `"length"` 면 `max_tokens` 에서 잘린 것이다.

### Thinking 모드

Qwen4 는 기본으로 생각(thinking)을 먼저 한다. 생각한 내용은 `content` 와 분리되어 `message.reasoning_content` 로 온다.
빠른 답이 필요하면 `"chat_template_kwargs": {"enable_thinking": false}` 로 끈다.

- **Qwen3 의 `/no_think` 접미사는 Qwen4 에서는 효과가 없다.** 답은 맞게 나와도 reasoning 은 그대로 만들어진다.
- 서지 처리용 JSON 스키마 자동 추가는 thinking 을 끈 요청에만 적용된다 (위 "JSON 스키마 자동 추가").

### 스트리밍

```bash
curl -N -X POST http://localhost:8080/llm/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen",
    "messages": [{"role": "user", "content": "파이썬으로 Hello World 작성해줘"}],
    "max_tokens": 300,
    "stream": true,
    "chat_template_kwargs": {"enable_thinking": false}
  }'
```

`data: {...}` 줄이 이어서 오고 `data: [DONE]` 으로 끝난다.
각 청크의 `choices[0].delta.content` 를 이어 붙이면 답이 된다 (thinking 을 켰으면 `delta.reasoning_content` 가 먼저 온다).
청크의 `model` 도 실제 모델명이다.

### Python 클라이언트 예시

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:8080/llm/v1",
    api_key="none",  # 인증 불필요
)

resp = client.chat.completions.create(
    model="qwen",
    messages=[{"role": "user", "content": "논문 초록을 한국어로 번역해줘: ..."}],
    max_tokens=1024,
    extra_body={"chat_template_kwargs": {"enable_thinking": False}},
)
print(resp.choices[0].message.content)
```

### OCR 결과와 결합 예시

```python
import time, requests
from openai import OpenAI

BASE = "http://localhost:8080"
llm = OpenAI(base_url=f"{BASE}/llm/v1", api_key="none")

# 1. OCR
with open("paper.pdf", "rb") as f:
    job_id = requests.post(f"{BASE}/ocr", files={"file": f}).json()["job_id"]
while True:
    job = requests.get(f"{BASE}/ocr/{job_id}").json()
    if job["status"] in ("done", "done_with_errors", "failed"):
        break
    time.sleep(10)

ocr_text = "\n\n".join(
    p["markdown"] for p in job["pages"] if p and p["status"] == "ok"
)

# 2. LLM 분석
resp = llm.chat.completions.create(
    model="qwen",
    messages=[
        {"role": "system", "content": "논문 OCR 결과를 분석해 핵심 내용을 정리하세요."},
        {"role": "user", "content": ocr_text[:8000]},
    ],
    max_tokens=1024,
    extra_body={"chat_template_kwargs": {"enable_thinking": False}},
)
print(resp.choices[0].message.content)
```

---

## 2-1. 임베딩 — Qwen3-Embedding-4B

OpenAI 호환 `/v1/embeddings`. nginx `/embed/` 가 앞부분을 떼고 `embed:8000/` 로 보낸다 (devlog 080).
compose 의 `embed` 서비스(`profiles: [embed]`, GPU 1 에 Qwen 과 함께)가 켜져 있을 때만 살아 있다.

- 모델 이름 `Qwen/Qwen3-Embedding-4B`. `dimensions` 로 차원을 줄일 수 있다(예: 1024). 결과는 L2 정규화돼 있다.
- 입력 하나는 **2,048 토큰까지**. 넘으면 400 이다. 클라이언트가 자르거나 `truncate_prompt_tokens` 를 보낸다.
- 질의에 붙이는 instruction(`Instruct: …\nQuery: …`)은 클라이언트가 직접 붙인다. 문서 쪽은 그대로 보낸다.
- 대량 백필은 `"priority": 10` 을 넣는다. 질의는 넣지 않는다(0). 숫자가 작을수록 먼저라, 백필 중에도 질의가 1초 안에 돌아온다.
- 인증 없음 (`/ocr`·`/llm` 과 같은 내부망 전제).

```bash
curl -s http://localhost:8080/embed/v1/embeddings -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen3-Embedding-4B","input":["trilobite cephalon"],"dimensions":1024}'
```

---

## 3. Chandra OCR — vLLM 직접 접근 (고급)

Wrapper를 거치지 않고 vLLM API에 직접 접근하는 방법.  
일반적으로는 Wrapper API를 사용하는 것을 권장한다.

| Method | Path | 설명 |
|---|---|---|
| `GET` | `/health` | Chandra 헬스체크 (vLLM) |
| `GET` | `/v1/models` | 모델 목록 |
| `POST` | `/v1/chat/completions` | 이미지→Markdown OCR |

```bash
# 이미지 OCR (base64 인코딩 필요)
IMG_B64=$(base64 -w0 page.jpg)
curl -X POST http://localhost:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d "{
    \"model\": \"chandra\",
    \"messages\": [{
      \"role\": \"user\",
      \"content\": [{
        \"type\": \"image_url\",
        \"image_url\": {\"url\": \"data:image/jpeg;base64,${IMG_B64}\"}
      }]
    }],
    \"max_tokens\": 4096
  }"
```

---

## 4. GPU 모드 전환

GPU 1을 OCR 또는 LLM 용도로 전환한다.

### LLM 모드 (기본)
GPU 0: OCR, GPU 1: Qwen4-35B-A3B (llama.cpp)

```bash
sudo /srv/ocrserver/mode-llm.sh
```

### OCR 모드
GPU 0 + GPU 1: OCR × 2 (처리량 2배)

```bash
sudo /srv/ocrserver/mode-ocr.sh
```

### 현재 모드 확인

```bash
docker ps --format "{{.Names}}: {{.Status}}" \
  | grep -E "llm|chandra"
```

---

## 5. 모니터링

### 웹 대시보드

`http://localhost:8080/` 접속 — Job 목록, 처리 상태, 페이지별 OCR 결과 확인.

### 서비스 상태 요약

```bash
echo "=== chandra-a ===" && curl -s http://localhost:8080/health
echo "=== llm ===" && curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/llm/health
echo "=== wrapper ===" && curl -s http://localhost:8080/api/stats
echo "=== containers ===" && docker ps --format "{{.Names}}: {{.Status}}"
```
