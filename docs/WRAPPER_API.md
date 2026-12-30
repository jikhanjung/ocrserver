# Wrapper API 명세

PDF 파일을 받아 페이지별 OCR을 수행하고 결과를 반환하는 비동기 Job API.  
내부적으로 vLLM(`datalab-to/chandra-ocr-2`)에 페이지 단위로 요청을 분산하며, 클라이언트는 서버 내부 구조를 알 필요 없다.

**Base URL**: `http://<host>:8080`

현재 배포 서버는 `http://172.16.112.150:8080` (KOPRI 내부망 전용, 인증 없음).
다른 컴퓨터에서 호출하는 방법과 주의사항은 [`ENDPOINTS.md` → 다른 컴퓨터에서 접속하기](./ENDPOINTS.md#다른-컴퓨터에서-접속하기) 참조.


> `/health` 는 wrapper 가 아니라 nginx 가 **vLLM(chandra)** 으로 보내는 OCR 백엔드 헬스체크다(이름은 vLLM 이 정함, 클라이언트가 사용 중이라 유지).
> 배포 확인은 `/healthz` 의 `version` 이 새 이미지 태그와 같은지로 한다.

---

## 엔드포인트 목록

| Method | Path | 설명 |
|---|---|---|
| `POST` | `/ocr` | PDF 제출, job_id 즉시 반환 |
| `GET` | `/ocr/{job_id}` | Job 상태 및 결과 조회 |
| `GET` | `/ocr` | 전체 Job 목록 조회 (pages 제외) |
| `GET` | `/api/stats` | Job 카운트 통계 |
| `GET` | `/api/services` | 백엔드 헬스 + OCR backend 가용성/권장 동시성 |
| `POST` | `/tasks/review` | OCR 검토 잡 제출 (PDF + OCR JSON) (아래 "OCR 검토 API") |
| `GET` | `/tasks/review/{job_id}` | 검토 상태·판정·고친 OCR JSON |
| `GET` | `/healthz` | wrapper 자신의 상태 — `{"status": "ok"\|"degraded"\|"unhealthy", "version", "role", "jobs", "figure_items": {상태: 수}}`. 도판·검토 워커가 정지 중이면 `figures_worker_paused: {paused_reason, paused_at, claude_paused_reason, claude_paused_at}` 가 더 붙는다(0.3.32, 정지가 없으면 키 없음, `status` 는 그대로). ok·degraded 200, unhealthy(DB 실패) 503. 형제 repo 와 같은 계약 |

---

## POST /ocr

PDF 파일을 제출하고 job_id를 즉시 반환한다. 처리는 백그라운드에서 비동기로 진행된다.

### Request

```
Content-Type: multipart/form-data
```

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `file` | binary | ✓ | PDF 파일 (최대 1 GiB, nginx `client_max_body_size 1100m`, 12-30). 1 GiB 파일은 답이 오기까지 10~20초 걸릴 수 있다(nginx 대기 120초) |
| `client_id` | string | – | 호출자 식별자. 미지정 시 dedup 키는 NULL. 헤더 대신 사용 가능 |
| `total_pages` | int | – | 페이지 수 힌트. 주면 첫 폴링부터 `total_pages`가 채워져 클라이언트가 큐 크기를 잡을 수 있다. 없거나 0 이하면 서버가 PDF를 파싱해 센다. 값이 틀려도 렌더 시점에 실제 값으로 덮어써진다 |
| `force` | bool | – | `true`면 **dedup을 완전히 건너뛰고** 새 job_id로 다시 OCR한다. 아래 **강제 재처리** 참조. 기본 `false` |

`client_id`는 form 필드 대신 **`X-Client-ID` HTTP 헤더**로도 전달할 수 있다. 둘 다 보낼 경우 form 필드가 우선한다.

### Response `200 OK`

신규 job이 만들어진 경우:

```json
{
  "job_id": "b41c324a-941c-41f6-bae3-efba4f9c44a4",
  "cached": false,
  "forced": false,
  "total_pages": 15
}
```

dedup에 걸려 기존 job을 돌려준 경우:

```json
{
  "job_id": "b41c324a-941c-41f6-bae3-efba4f9c44a4",
  "cached": true,
  "in_progress": false,
  "total_pages": 15
}
```

| 필드 | 있을 때 | 설명 |
|---|---|---|
| `job_id` | 항상 | Job 식별자 (UUID v4) |
| `cached` | 항상 | `true`면 기존 job을 그대로 반환(신규 OCR 미수행). 아래 **중복 제거** 참조 |
| `total_pages` | 항상 | 페이지 수 (요청 힌트 → 없으면 서버 파싱 → 기존 job이면 그 job의 값). 파싱 실패 시 0 |
| `forced` | `cached=false` | 요청의 `force` 값을 그대로 반환 |
| `in_progress` | `cached=true` | 매칭된 job이 아직 `queued`/`processing`이면 `true`. 이때는 `GET /ocr/{job_id}` 폴링을 계속해야 한다 |

### 503 — 모드 전환 중

`mode-ocr.sh`/`mode-llm.sh`로 GPU 모드를 바꾸는 동안 `POST /ocr`은 `503 {"detail": "mode switch in progress, please retry shortly"}`를 돌려준다. 수십 초 뒤 재시도하면 된다.

### 중복 제거 (dedup)

`force`가 없으면 제출 시 아래 순서로 기존 job을 찾고, 있으면 그 `job_id`를 돌려준다(GPU 시간 절약).

1. **해시 매칭** — 같은 `(file_hash, client_id)`이고 status가 `done`·`processing`·`queued` 중 하나인 job. `done`이 우선, 같은 status면 최신 것. 진행 중인 job도 매칭되므로 클라이언트가 job_id를 잃어버리고(재시작, 새로고침) 다시 올려도 같은 파일이 두 번 돌지 않는다. **`failed`는 매칭하지 않는다** — 실패한 파일은 그냥 다시 올리면 재시도된다.
2. **파일명 fallback** — 1에서 못 찾으면 `(filename, total_pages, client_id)`가 같고 `file_hash`가 NULL인 `done` job. 해시를 저장하지 않던 옛 버전의 row를 구제하기 위한 것으로, 매칭되면 그 row에 지금 해시를 채워 넣는다. 해시가 이미 있는 row는 대상이 아니므로 새로 만든 job끼리 파일명만 같다고 섞이지는 않는다.

`client_id`가 다르면 같은 PDF여도 **별개 job으로 새로 처리**된다. `client_id` 미지정(NULL)끼리도 서로 dedup된다.

### 강제 재처리 (`force=true`)

이전 결과에 빈 페이지가 섞였다든지 해서 다시 뽑고 싶을 때 쓴다. 동작:

- dedup을 전혀 타지 않고 **새 job_id**로 처음부터 OCR한다. 응답은 `cached=false, forced=true`.
- 이전 job row와 그 결과는 **지우지 않는다.** 같은 파일에 job이 여러 개 남게 되고, 이후 `force` 없는 재제출은 그중 **가장 최근 job**을 돌려준다. 옛 결과가 필요하면 job_id를 따로 보관해 둘 것.
- 재실행 결과가 이전과 같다는 보장은 없다. wrapper는 OCR 요청에 temperature/seed를 고정하지 않으므로 `force`는 "재생성"이지 "재현"이 아니다. 재현성이 필요한 쪽은 job_id 기준으로 결과를 보관하는 편이 맞다.

### 예시

```bash
# 익명 (client_id 없이)
curl -X POST http://localhost:8080/ocr \
  -F "file=@paper.pdf"

# form 필드로 client_id 지정
curl -X POST http://localhost:8080/ocr \
  -F "file=@paper.pdf" \
  -F "client_id=papermeister"

# 헤더로 client_id 지정
curl -X POST http://localhost:8080/ocr \
  -H "X-Client-ID: papermeister" \
  -F "file=@paper.pdf"

# 페이지 수 힌트 + 강제 재처리
curl -X POST http://localhost:8080/ocr \
  -F "file=@paper.pdf" \
  -F "client_id=papermeister" \
  -F "total_pages=15" \
  -F "force=true"
```

---

## GET /ocr/{job_id}

Job 상태와 전체 결과(pages 포함)를 반환한다.

### Response `200 OK`

```json
{
  "job_id": "b41c324a-941c-41f6-bae3-efba4f9c44a4",
  "filename": "paper.pdf",
  "client_id": "papermeister",
  "status": "done",
  "submitted_at": 1778650895.506,
  "total_pages": 15,
  "done_pages": 15,
  "failed_pages": 0,
  "pages": [
    {
      "page": 0,
      "markdown": "<div data-bbox=\"...\">...</div>",
      "duration_ms": 28413,
      "status": "ok"
    },
    ...
  ]
}
```

### Response `404 Not Found`

```json
{ "detail": "job not found" }
```

### status 값

| 값 | 의미 |
|---|---|
| `queued` | 접수됨, 아직 처리 시작 전 |
| `processing` | 페이지 처리 중 |
| `done` | 전 페이지 성공 완료 |
| `done_with_errors` | 완료했으나 일부 페이지 실패 |
| `failed` | PDF 파싱 실패 등 job 전체 오류 |

### pages 배열

- 인덱스는 0-based 페이지 번호
- 처리 전 페이지는 `null`
- 성공 페이지:

```json
{
  "page": 0,
  "markdown": "...",
  "duration_ms": 28413,
  "status": "ok",
  "truncated": false,
  "temperature": 0.0,
  "backend": "local",
  "model": "chandra-ocr-2"
}
```

- `truncated` (0.3.30): `true` 면 세 번 읽어도 끝까지 읽지 못했거나 글이 많이 빠진 쪽이다. `status` 는 `ok` 이고 `markdown` 은 가장 많이 읽은 결과다. `null` 이면 0.3.30 전에 읽어 모르는 쪽
- `temperature` (0.3.30): 저장된 결과를 읽은 온도. 0 에서 잘리거나 되풀이하면 0.3, 그다음 1.0 으로 다시 읽는다 (devlog 075)
- `backend`, `model` (0.3.31): 이 쪽을 읽은 서버 이름과 모델 표시. 로컬 chandra 는 `local`. 전에 읽은 쪽은 `null`
- 실패 페이지:

```json
{
  "page": 3,
  "error": "HTTP 500 ...",
  "duration_ms": 1200,
  "status": "failed"
}
```

### 예시

```bash
# 상태 확인
curl http://localhost:8080/ocr/b41c324a-941c-41f6-bae3-efba4f9c44a4

# 완료 여부만 확인
curl -s http://localhost:8080/ocr/<job_id> \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['status'])"
```

---

## GET /ocr

전체 Job 목록을 반환한다. `pages` 배열은 포함되지 않는다.

### Query parameters

| 이름 | 타입 | 설명 |
|---|---|---|
| `client_id` | string | 지정 시 해당 client의 job만 반환. 미지정 시 전체 반환(NULL 포함) |

### Response `200 OK`

```json
[
  {
    "job_id": "b41c324a-...",
    "filename": "paper.pdf",
    "client_id": "papermeister",
    "status": "done",
    "submitted_at": 1778650895.506,
    "total_pages": 15,
    "done_pages": 15,
    "failed_pages": 0
  }
]
```

### 예시

```bash
# 전체
curl http://localhost:8080/ocr

# 특정 client
curl 'http://localhost:8080/ocr?client_id=papermeister'
```

---

## GET /api/stats

Job 카운트 + OCR 백엔드 capacity. 클라이언트가 자주 폴링해도 부담 없도록 백엔드 헬스 프로브 결과를 5초간 캐시한다.

### Response `200 OK`

```json
{
  "counts": {
    "total": 143,
    "queued": 0,
    "processing": 2,
    "done": 136,
    "done_with_errors": 2,
    "failed": 3
  },
  "ocr_backends_alive": 1,
  "ocr_backends_total": 2,
  "recommended_concurrency": 6,
  "mode": "llm+ocr",
  "uptime_s": 14,
  "concurrency": 6,
  "concurrency_max": 12,
  "vllm_url": "http://nginx:80"
}
```

| 필드 | 설명 |
|---|---|
| `counts` | status별 job 개수 |
| `ocr_backends_alive` | health 200 응답한 OCR 백엔드 수 |
| `ocr_backends_total` | 등록된 OCR 백엔드 수 (`OCR_BACKENDS` env) |
| `recommended_concurrency` | **호출자의** in-flight 페이지 권장값 = 사용 가능 슬롯(`min(concurrency, alive × OCR_PER_BACKEND_CONCURRENCY)`)을 활성 클라이언트 수로 나눈 몫(올림). `?client_id=` 또는 `X-Client-ID`로 자신을 밝히면 정확. 아래 **클라이언트 간 공평 분배** 참조 |
| `recommended_concurrency_new_client` | 지금 **새 클라이언트가 합류하면** 받을 값 (0.2.5+). `client_id` 없이 불렀고 아직 제출 전이면 **이 값을 쓸 것**. 자신을 밝힌 호출자에겐 위 값과 같다 |
| `client_id` | 호출자가 밝힌 id 그대로, 없으면 `null`. 두 권장값이 다르면 id를 안 준 것 |
| `mode` | 운영 모드 라벨 (아래 표) |
| `concurrency` | wrapper 전체 in-flight 페이지 상한의 **현재 값** (0.3.18+). 살아 있는 OCR 백엔드 수 × `OCR_PER_BACKEND_CONCURRENCY`(6) 를 따라 실행 중에 바뀐다 — 늘 때는 즉시, 줄 때는 probe 3회(약 30초) 연속 확인 뒤. 0.3.17 까지는 `OCR_CONCURRENCY` 고정값 |
| `concurrency_max` | 위 값의 상한 (`OCR_CONCURRENCY`, 0.3.18+) |
| `active_clients` | 지금 페이지가 처리 중이거나 대기 중인 `client_id` 수 |

#### `mode` 값

GPU 2장 환경 기준 실제 등장하는 값은 다음과 같다.

| 값 | 의미 | 비고 |
|---|---|---|
| `2ocr` | OCR 백엔드 2개 alive (LLM 없음) | `mode-ocr.sh` |
| `llm+ocr` | OCR 1개 + LLM | `mode-llm.sh` (기본) |
| `1ocr` | OCR 1개만 alive, LLM 없음 | OCR 모드에서 한쪽 다운 등 |
| `llm` | OCR 없음, LLM만 alive | OCR 일시 다운 |
| `down` | OCR 백엔드 없음 (LLM도 없음) | |

### 클라이언트 사용 예 (큐 깊이 자동 조정)

```python
stats = requests.get("http://localhost:8080/api/stats").json()
target_inflight = stats["recommended_concurrency"]   # 내 몫: 혼자면 12(OCR×2)/6(OCR+LLM), 둘이면 절반
# 큐에 target_inflight 미만 남으면 추가 PDF 제출
```

---

## GET /api/services

`/api/stats`보다 상세한 백엔드별 헬스. 같은 캐시(5초 TTL) 공유.

### Response `200 OK`

```json
{
  "chandra": {"status": "ok", "http_status": 200},
  "llm":     {"status": "ok", "http_status": 200},
  "ocr_backends": {
    "alive": 1,
    "total": 2,
    "per_backend_concurrency": 6,
    "recommended_concurrency": 6,
    "recommended_concurrency_new_client": 3,
    "client_id": null,
    "active_clients": 2,
    "per_backend": {
      "chandra-a": {"status": "ok", "http_status": 200},
      "chandra-b": {"status": "down", "error": "..."}
    }
  },
  "scheduler": {
    "total": 12,
    "active_clients": 2,
    "per_client_limit": 6,
    "inflight": 12,
    "waiting": 30,
    "per_client": {
      "papermeister": {"inflight": 6, "waiting": 12},
      "labnotes":     {"inflight": 6, "waiting": 18}
    }
  },
  "_meta": {
    "chandra_url": "http://nginx:80/health",
    "llm_url":     "http://nginx:80/llm/health",
    "concurrency": 6,
    "concurrency_max": 12,
    "mode": "llm+ocr",
    "probe_age_s": 0.3,
    "uptime_s": 32,
    "images": {
      "nginx": "nginx:alpine",
      "wrapper": "honestjung/ocrwrapper:0.2.3",
      "llmwrapper": "honestjung/ocrwrapper:0.2.3",
      "chandra-a": "honestjung/ocrserver:0.1.1",
      "chandra-b": "honestjung/ocrserver:0.1.1",
      "llm": "ghcr.io/ggml-org/llama.cpp@sha256:…"
    },
    "llm_model": "Qwen4-35B-A3B-Q4_K_M",
    "llm_gpus": 1
  }
}
```

| `scheduler` 필드 | 설명 |
|---|---|
| `total` | wrapper 전체 in-flight 페이지 상한 (`OCR_CONCURRENCY`) |
| `active_clients` | 지금 페이지가 돌고 있거나 대기 중인 `client_id` 수 |
| `per_client_limit` | 지금 활성인 클라이언트 하나가 가져갈 수 있는 슬롯 수 = `ceil(total / active_clients)`. 호출자 관점의 값은 `ocr_backends.recommended_concurrency` |
| `inflight` / `waiting` | 전체 처리 중 / 슬롯 대기 중 페이지 수 |
| `per_client` | 활성 클라이언트별 처리 중·대기 페이지 수. `client_id` 없는 요청은 `"(none)"` |

| `_meta` 필드 | 설명 |
|---|---|
| `mode` | 살아 있는 서비스로 추론한 운영 모드. `2ocr` (chandra ×2), `llm+ocr` (chandra + LLM), `1ocr` (chandra 하나만, LLM 없음), `llm` (LLM만), `llmx2` (LLM이 GPU 2장 점유), `down` (전부 죽음). 전환 중에는 `1ocr` 같은 중간값이 잠깐 보인다 |
| `probe_age_s` | 헬스 캐시 나이 (0~5). freshness 확인용 |
| `images` | 배포 compose의 서비스별 이미지 태그. 클라이언트가 붙어 있는 wrapper/chandra 버전을 여기서 확인 |
| `llm_model` | compose의 LLM 서비스가 띄우는 HF 모델 id. LLM 미구성 시 `null` |
| `llm_gpus` | LLM 서비스에 배정된 GPU 수 |

---

## 클라이언트 간 공평 분배 (wrapper 0.2.4+)

wrapper는 전체 in-flight 페이지를 `OCR_CONCURRENCY`(OCR×2 모드 12, OCR+LLM 모드 6)로 제한하는데, 이 슬롯을 **활성 클라이언트 수로 나눠** 배분한다.

- 활성 클라이언트 = 지금 페이지가 처리 중이거나 슬롯을 기다리는 `client_id`. 없는 요청은 전부 하나(`None`)로 묶인다.
- 클라이언트당 상한 = `ceil(OCR_CONCURRENCY / 활성 클라이언트 수)`. 혼자면 12 전부, 둘이면 6씩, 셋이면 4씩.
- 상한은 페이지 하나를 시작할 때마다 다시 계산된다. 한쪽이 끝나면 남은 쪽은 페이지 한 장 처리 시간 안에 12로 되돌아간다.
- 0.2.3까지는 단순 FIFO 세마포어여서, A가 500쪽 PDF를 먼저 넣으면 뒤에 온 B는 A가 거의 끝날 때까지 시작하지 못했다. 이제는 B가 오는 즉시 절반을 받는다.

그래서 **여러 프로젝트가 같은 서버를 쓰려면 `client_id`를 서로 다르게** 주는 것이 중요하다. 같은 `client_id`(또는 둘 다 없음)면 한 클라이언트로 묶여 분배가 일어나지 않는다. 현재 분배 상태는 `/api/services`의 `scheduler`, 요약은 `/api/stats`의 `active_clients`·`recommended_concurrency`에서 본다.

`/api/stats`·`/api/services`는 권장값을 두 개 돌려준다:

| 상황 | 쓸 값 |
|---|---|
| `client_id` 없이 호출, 아직 제출 전 | `recommended_concurrency_new_client` |
| `?client_id=myapp`(또는 `X-Client-ID`)으로 호출 | `recommended_concurrency` (제출 전이든 진행 중이든 정확한 자기 몫) |
| `client_id` 없이 호출, 이미 진행 중 | 자신이 활성 수에 포함돼 있으므로 `recommended_concurrency` — 단 다른 익명 클라이언트와 구분이 안 되니 id를 주는 편이 낫다 |

id를 주면 두 값이 같아진다. 다르게 나온다면 id가 전달되지 않은 것이다. 응답의 `client_id` 필드로 서버가 무엇을 받았는지 확인할 수 있다.

---

## 폴링 패턴

```python
import time, requests

# 1. 제출 (client_id 선택)
res = requests.post(
    "http://localhost:8080/ocr",
    files={"file": open("paper.pdf", "rb")},
    data={"client_id": "papermeister"},   # 또는 headers={"X-Client-ID": "..."}
)
job_id = res.json()["job_id"]

# 2. 완료 대기
while True:
    job = requests.get(f"http://localhost:8080/ocr/{job_id}").json()
    print(f"{job['done_pages']}/{job['total_pages']} pages done")
    if job["status"] in ("done", "done_with_errors", "failed"):
        break
    time.sleep(10)

# 3. 결과 사용
for page in job["pages"]:
    if page and page["status"] == "ok":
        print(page["markdown"])
```

---

## 도판 분할 잡 API (wrapper 0.3.0+, P02)

> **0.3.24 부터 경로 이름은 `/tasks/…`** 다 — 아래 표의 `/figures/…` 는 모두 `/tasks/…` 로도 같은 동작을 한다
> (`/figures/{kind}` = `/tasks/{kind}`, `/api/figures` = `/api/tasks`, `/internal/figures/*` = `/internal/tasks/*`).
> 옛 이름은 별칭으로 남는다. 응답 모양·내부 테이블은 그대로. 검토(`review`)는 같은 작업 시스템의 kind 하나지만
> 입구가 따로다(`POST /tasks/{kind}` 에 `review` 를 보내면 400).

OCR 과 별개의 잡 종류. 실행은 **호스트 워커**(`scripts/figures_worker.py`, Codex CLI / gpt-6-astra)가 하고
wrapper 는 접수·큐·결과 저장만 한다. 프롬프트와 결과 JSON 스키마는 **요청에 실려 온다** — 서버는 도메인을
모르고 구조만 검증한다. 쪽 번호는 모두 **0-based**. 설계: `devlog/20260916_P02_figure_split_service_design.md`,
클라이언트 계약: PaperMeister `docs/figure_pipeline_client_plan.md`.

| 메서드 | 경로 | 역할 |
|---|---|---|
| `HEAD/GET` | `/pdfs/{file_hash}` | 서버에 PDF 가 있는가 (200 / 404) |
| `POST` | `/pdfs` | multipart `file` (+`client_id`) → `{file_hash, existed, size}`. OCR 없이 보관만. 201 |
| `POST` | `/figures/workspace` | `{client_id, file_hash, ocr_digest, pages:[{page, markdown}]}` — 논문 쪽별 OCR 텍스트. PDF 가 없으면 404 `pdf_missing`. 201 |
| `HEAD/GET` | `/figures/workspace/{file_hash}/{ocr_digest}` | 작업 폴더 텍스트가 있는가 |
| `POST` | `/figures/{kind}` | `kind` ∈ `detect` \| `link` \| `panels`. 202 `{job_id, total, cached, queued}` |
| `GET` | `/figures/{kind}/{job_id}` | 잡 + 항목별 결과 |
| `GET` | `/figures/jobs?client_id=&kind=&status=` | 목록 (결과 본문 없음) |
| `POST` | `/figures/{kind}/{job_id}/resume?retry_errors=` | 실패·예산 소진 항목 재큐. `retry_errors=true` 면 시도 횟수 초기화 |
| `POST` | `/figures/{kind}/{job_id}/cancel` | 잡의 대기·처리 중 항목을 `cancelled` 로. 처리 중이던 세션은 워커가 다음 heartbeat(≤60 s)에서 끊는다. 멱등 |
| `POST` | `/figures/worker/resume` | 치명 정지(로그인 만료·한도) 해제 — 전역 정지와 Claude 정지(검토, 0.3.24) 둘 다. 호스트에서 원인을 고친 뒤 호출 |
| `POST` | `/figures/worker/limit` | `{"max_workers": N, "min_interval_s": S, "backfill_interval_s": B, "backfill_screen_pause_s": P}` — 동시에 항목을 잡는 워커 수 상한(0.3.11), 워커별 호출 간격(0.3.12), 검토 백필 간격(0.3.24, 기본 `REVIEW_BACKFILL_INTERVAL`=60), 백필 1차 거르기의 `/llm` 요청 사이 쉼(0.3.26, 기본 `REVIEW_BACKFILL_SCREEN_PAUSE`=1.0, 소수 가능). 보낸 키만 바뀌고 `null`=env 기본값(`FIGURES_MAX_WORKERS`/`FIGURES_MIN_INTERVAL`). `max_workers` `0`=무제한. 넘는 워커는 claim 에서 빈 응답을 받고 대기만 한다(상한 검사는 claim UPDATE 안에서 원자적, 0.3.13). 값은 DB 에 남아 재시작 뒤에도 유지 |
| `GET` | `/api/figures` | 대시보드 요약 (워커 상태·큐·24h 호출·마지막 오류) |
| `GET` | `/api/figures/items?status=&kind=&client_id=&limit=` | 항목 목록 — 진행·대기 먼저, 그다음 최근 완료 순. 항목마다 쪽수·시도·경과·토큰·결과 요약(link: 도판/항목/skipped, panels: 패널 수, detect: 도판/dismiss)·오류 |
| `GET` | `/figures` | **큐 페이지** (HTML, 30초 자동 갱신) — 워커 상태, 진행/대기/완료 수, 편당 평균과 남은 시간 추정, 항목 표 |
| `POST` | `/internal/figures/*` | 워커 전용 (claim · heartbeat · result · **release**(종료 시 즉시 재큐, 시도 환불) · worker/status · **worker/autoresume**(0.3.32, 로그인 정지만 해제) · workspace). `X-Worker-Token` + nginx 에서 loopback·docker 브리지만 허용 |

### POST /figures/{kind}

```json
{ "client_id": "papermeister-…",
  "file_hash": "<sha256>",
  "ocr_digest": "<캐시 JSON 해시>",          // detect·link 필수 (작업 폴더 키). panels 는 선택
  "items": [ { "key": "f12@…", … } ],       // kind 별 필드는 아래. key 는 응답에 그대로 돌아온다
  "prompt": { "version": "detect-v1-…", "instructions": "…", "schema": { … } },
  "options": { "model": "gpt-6-astra", "effort": "high", "dpi": 216 },
  "force": false }
```

| kind | item 필수 필드 | 선행 조건 |
|---|---|---|
| `detect` | `page` (쪽 단위 항목, PaperMeister 099 §4), `hint_boxes` (bbox 목록, 0개 가능 — 쪽 의심 자리표시), `figure_keys` (선택, 상자와 같은 순서) | PDF + 작업 폴더 |
| `link` | `figures: [{figure_id, page, bbox_page_1000, …}]` | PDF + 작업 폴더 |
| `panels` | `page`, `bbox_page_1000`, `caption`, `entries` | PDF |

- **dedup**: `(kind, file_hash, ocr_digest, item 내용, prompt, options)` 해시가 같은 항목이 같은 `client_id` 로
  `done` 이면 재호출 없이 그 결과를 복사한다(`cached`). `force: true` 로 우회.
- 항목 상태: `queued` → `processing` → `done` | `failed`(시도 3회 소진) | `budget_exhausted`(세션 상한) | `cancelled`.
  잡 상태: `queued` | `processing` | `done` | `done_with_errors` | `failed` | `cancelled`.
- 워커의 치명 오류(로그인 만료·CLI 없음·사용량 한도)는 **시도로 세지 않고** 항목을 큐로 되돌리며 워커를
  `paused` 로 둔다. `GET` 응답의 `worker.state`·`paused_reason` 으로 보인다. 해제는 `POST /figures/worker/resume`.
- 로그인 판정(워커 0.3.28): `codex login status`·`claude auth status` 를 20초 간격 3회까지 묻고, 세 번 모두
  "로그아웃" 이라고 답할 때만 치명으로 본다. 출력 없음·시간 초과처럼 판정할 수 없는 답은 정지 사유가 되지 않는다.
  로그인 사유로 정지된 동안 워커는 5분마다 다시 확인하고, 정상이면 `POST /internal/figures/worker/autoresume
  {engine: codex|claude}` 로 그 정지를 스스로 푼다. 사용량 한도·CLI 없음 정지는 여전히 `/figures/worker/resume` 으로만 풀린다.
- 호출 간격 `FIGURES_MIN_INTERVAL`(기본 300 s) 은 워커가 지키고 서버는 알려만 준다.
- 결과 TTL 30일, 작업 폴더 TTL 7일 (기동 시 정리). 진실의 원천은 클라이언트 DB.

### GET /figures/{kind}/{job_id}

```json
{ "job_id": "…", "kind": "panels", "status": "processing", "total": 12, "done": 5, "failed": 0, "cached": 3,
  "items": [ { "key": "f12@…", "status": "done", "attempts": 1, "result": { … 클라이언트 스키마 그대로 … },
               "elapsed_s": 97.3, "usage": { … }, "model": "gpt-6-astra", "completed_at": 1789… },
             { "key": "f13@…", "status": "queued", "attempts": 0 } ],
  "worker": { "state": "sleeping", "alive": true, "paused_reason": null, "next_call_at": 1789…, "min_interval_s": 300 } }
```

### 워커가 모델에 주는 입력 (프롬프트 작성자용)

워커(`scripts/figures_worker.py`)는 요청의 `prompt.instructions` 뒤에 `=== INPUT (JSON) ===` 구분선과 JSON 하나를 붙여
`codex exec` 의 stdin 으로 보낸다. `prompt.schema` 는 `--output-schema` 로 강제된다. JSON 모양:

| kind | 작업 디렉터리(`-C`) | `--image` | INPUT JSON |
|---|---|---|---|
| `detect` | 논문 작업 폴더 | `items/<id>/target.png` (대상 쪽 150dpi, 힌트 상자들 빨강 + 순서 번호, 쪽 전체 상자는 안 그림, 쪽 번호 라벨) | `{kind, item: <요청 항목 그대로>, workspace: {pdf_pages, page_numbering:"0-based", text_dir, all_text, pages_dir, page_dpi}, target_image: {path, width, height, dpi, hint_box_drawn}}` |
| `link` | 논문 작업 폴더 | 없음 | `{kind, item, workspace: {…}}` |
| `panels` | 항목 폴더 (`figure.png` 만) | `figure.png` (bbox 크롭, `options.dpi` 기본 216, 긴 변 4000px 상한) | `{kind, item, image: {path, width, height, dpi, pdf_clip_xyxy_points}, image_width, image_height, original_caption, existing_subfigures}` — 뒤 넷은 fsis `astra_panels.py` 프롬프트 호환 |

작업 폴더(`/srv/ocrserver/figure_ws/{file_hash}/{ocr_digest}/`, 논문당 한 번 생성):
`README.txt` · `text/pNNN.txt`(쪽별 OCR 텍스트, 블록마다 `[Label x0 y0 x1 y1] text`, 그림 블록은 `[image: alt]`) ·
`text/all.txt`(`=== page N ===` 구분) · `pages/pNNN.png`(100dpi 전 쪽) · `items/<id>/{figure.json, target.png, run/aN/}`.
detect·link 의 지시문은 "필요하면 앞뒤 쪽을 열고 `text/all.txt` 를 grep 하라" 를 담아야 한다 — 폴더는 `--sandbox read-only`
로 열려 있고 Codex 는 이미지도 스스로 연다(2026-09-16 실측). 실행 산출물(`prompt.txt`, `schema.json`, `response.json`,
`events.jsonl`, `stderr.log`, `run.json`)은 `run/a<시도>/` 에 남는다.

### 워커 운영

- 유닛: `scripts/systemd/ocrserver-figures-worker.service` (User=jikhanjung — codex 로그인이 그 홈에 있다). 설치는 파일 머리말.
- 한 번에 한 항목, 호출 사이 `min_interval_s`(서버가 claim 응답으로 알려줌) 대기. 빈 큐면 30 s 마다 claim.
- 세션 상한: detect 600 s · link 1200 s · panels 600 s (`FIGURES_SESSION_TIMEOUT_*`; 라이브 `.env` 는 link 3600). 넘으면 프로세스 그룹 kill →
  `budget_exhausted`. 첫 실제 link(46쪽)가 968 s 였다(devlog 047).
- **stall 감시**: codex stdout 이 `FIGURES_IDLE_TIMEOUT`(기본 900 s) 동안 늘지 않으면 kill → `failed`(재시도). 스트림의
  `Reconnecting…` 알림은 실패가 아니다(턴이 완료되면 `done`).
- 치명(`login required`·`Codex CLI not found`·`usage limit`·`rate limit`) 은 호출 전 `codex login status` 와 호출 후
  stdout+stderr 에서 찾는다. stderr 의 `failed to refresh available models`·`backend-api/ps/mcp` 는 이 망의 상시 노이즈라 제외.
- 결과 검증: 워커가 `prompt.schema` 로 type/required/properties/items/enum 만 검사(호스트에 jsonschema 없음). 위반이면 `failed`.
  도메인 검증은 클라이언트 몫.
- 로그: `journalctl -u ocrserver-figures-worker -f`. 상태는 `/status` 카드와 `GET /api/figures`.

### 환경변수 (0.3.0 추가)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `FIGURES_WORKER_TOKEN` | (없음) | 비어 있으면 `/internal/figures/*` 가 503 — 워커가 붙을 수 없다 |
| `FIGURES_MIN_INTERVAL` | `300` | 워커 호출 최소 간격(초). 서버는 claim 응답으로 알려준다 |
| `FIGURES_MAX_ATTEMPTS` | `3` | 항목당 시도 |
| `FIGURES_HEARTBEAT_TIMEOUT` | `1800` (라이브 `.env`: 4200) | 이 시간 동안 heartbeat 없는 `processing` 항목은 큐로 복귀. 그 항목을 잡았던 워커가 다시 claim 하면 기다리지 않고 바로 복귀한다(0.3.28, 시도 횟수가 남았을 때. 워커마다 `FIGURES_WORKER_ID` 가 달라야 한다). **워커 세션 상한보다 길어야 한다** |
| `FIGURES_RESULT_TTL_DAYS` / `FIGURES_WORKSPACE_TTL_DAYS` | `30` / `7` | 기동 시 정리 |

## OCR 검토 API (wrapper 0.3.24+, PaperMeister P03)

OCR 결과에서 **같은 문서 안 다른 곳과 어긋나는 단어**(오인식 후보)를 찾아, PDF 이미지를 보고 판정해 고친다.
판정 규칙은 전부 wrapper(`wrapper/review_rules.py`)에 있고, 호출자는 PDF 와 OCR JSON 을 보내고 결과 JSON 을 받는다.
설계: PaperMeister `devlog/20261215_P03_OCR_Review_Design.md`, ocrserver `devlog/20261215_069_*`.

판정 구성: 후보 찾기(규칙, 비용 없음) → **1차 거르기 Qwen4**(`/llm` 비전, 온도 0, 항목당 ~1.2 s, 동시 1건)
→ **Opus 최종**(호스트 워커의 `claude -p`, 20건씩) → Opus 가 `REREAD` 라 한 것만 쪽 전체로 다시 읽기(5건씩).
1차 거르기가 "OCR 맞음"이라 한 후보는 Opus 로 가지 않는다 — 단 `needs_opus` 는 항상 간다.

### POST /tasks/review

`multipart/form-data`

| 필드 | 필수 | 설명 |
|---|---|---|
| `file` | ✓ | PDF. 서버 PDF 저장소(`/pdfs` 와 같은 곳, sha256 이름)에 보관된다 |
| `ocr_json` | ✓ | 그 PDF 의 OCR JSON — 파일 파트 또는 텍스트 필드. `/ocr` 결과와 같은 모양: `pages[].page`(**0부터**), `pages[].markdown`(Chandra HTML). 다른 키는 그대로 보존된다 |
| `client_id` | – | 호출자 (헤더 `X-Client-ID` 도 됨) |
| `apply` | – | `true`(기본) 고친 OCR JSON 까지 / `false` 판정만 |
| `priority` | – | `high` / `normal`(기본) / `backfill`. 이 순서로 처리한다 |
| `profile` | – | 규칙 묶음. `default`(기본, 일반 문서) / `paleo`(+ 학명 어미 → `needs_opus`). 모르는 값은 400 |

응답 `200`:

```json
{"job_id": "…", "status": "queued", "review_version": "j1/f2/default@1+paleo@1/scoda-20261215"}
```

- `status: "deferred"` + `retry_after`(초): Claude 엔진이 멈춰 있을 때(사용량 한도·로그인). 잡은 **받아서 큐에 둔다** —
  기다릴지 검토 없이 갈지는 호출자가 정한다. 백필 간격은 deferred 사유가 아니다(백필은 원래 천천히 간다).
- 같은 PDF·같은 페이지 텍스트·같은 `review_version` 으로 끝난 잡이 있으면(그리고 그 파일이 남아 있으면) 그 잡을
  `{"job_id", "status": "done", "reused": true}` 로 돌려준다 (편의일 뿐, 비용은 아래 판정 캐시가 줄인다).
- 400: `file` 이 PDF 아님 / `ocr_json` 없음·JSON 아님·`pages` 비었음·`page` 가 0 이상 정수 아님·중복 / 모르는 `priority`·`profile`.
- 업로드 상한: nginx 1100m, 필드당 `REVIEW_MAX_UPLOAD_MB`(compose 기본 1100, 코드 기본 512). PDF 1 GiB 까지 (12-30).

**`review_version`** = `<judge_version>/<filter_version>/<profile id>[/<taxa snapshot>]`
(0.3.25: `j1/f2/default@1` 또는 `j1/f2/default@1+paleo@1/scoda-20261215`; 0.3.24 는 `j1/f1/…`).
- `judge_version`(`j1`): 1차 거르기·Opus 의 모델·온도·프롬프트·받아 적기 정리 규칙. 바뀌면 캐시를 새로 쌓는다.
- `filter_version`(`f1`): 후보 찾기·어형 거르개. 이것만 바뀌면 기존 판정을 그대로 재사용한다.
- profile id: profile 과 그 기반 profile 의 버전 (`paleo` 는 `default` 위에 얹힌다). 나중에 profile 을 세분해도 같은 모양.
  판정 쪽 규칙(`needs_opus`)이 바뀔 때만 올린다 — 캐시 키에 들어간다.
- taxa snapshot (0.3.25, `paleo`): `taxon_dict` 후보가 대조하는 학명 목록의 이름(SCODA 스냅샷). 후보 쪽이라 캐시 키에는
  넣지 않는다 — 스냅샷이 바뀌어도 같은 후보의 판정은 재사용된다.

**판정 캐시(후보 단위)**: 키 = (`pdf_sha256`, `page`, `old`, `cand`, `n`, `judge_version`, profile id) — `n` 은 그 쪽에서
`old` 가 몇 번째로 나오는지(1부터). 판정은 "그 PDF 그 쪽에 인쇄된 단어"에 대한 답이라 OCR JSON 이 달라도(키 순서·공백·
다른 쪽 텍스트) 같은 후보는 다시 판정하지 않는다. `offset` 은 키에 넣지 않는다. 판정 실패(`unjudged`)는 캐시하지 않는다.

### GET /tasks/review/{job_id}

```json
{
  "job_id": "…", "status": "queued|processing|deferred|done|failed|cancelled|expired",
  "error": "", "review_version": "j1/f2/default@1+paleo@1/scoda-20261215",
  "submitted_at": 1797…, "completed_at": 1797…,
  "progress": {"done": 2},
  "review": {
    "review_version": "j1/f2/default@1+paleo@1/scoda-20261215", "profile": "paleo",
    "models": {"screen": "Qwen4-35B-A3B-Q4_K_M", "final": "claude-opus-5-5"},
    "cost_usd": 0.0572,
    "counts": {"candidates": 4, "cached": 0, "applied": 2, "kept": 2, "unreadable": 0, "unjudged": 0, "stale": 0,
               "propagated": 0},
    "items": [
      {"page": 5, "offset": 2021, "n": 1, "bbox": [102, 330, 488, 612],
       "old": "EEFFELLITHUS", "cand": "Eiffellithus", "signal": "consistency",
       "italic": false, "needs_opus": true, "A": "Eiffellithus", "B": "EEFFELLITHUS",
       "screen": "B", "screen_read": "Eiffellithus",
       "final": "B", "final_read": "Eiffellithus", "reread": false,
       "label": "cand", "new": "Eiffellithus", "new_offset": 2021,
       "status": "applied", "cached": false, "same_as": null}
    ],
    "job_id": "…", "completed_at": 1797…
  },
  "ocr": { "…": "apply=true 일 때만: 받은 OCR JSON 그대로에 markdown 만 고치고 최상위 review 키를 더한 것" }
}
```

- `review`·`ocr` 는 `status: "done"` 일 때만 있다. 진행 중에는 `progress`(항목 상태별 수: 검토 한 편 = screen 1 + final
  20건당 1 + reread 5건당 1)만.
- `deferred`: Claude 엔진 정지 중이고 이 잡이 그 때문에 기다리는 중. `retry_after`·`paused_reason` 이 붙는다.
  정지 중에도 Qwen 1차 거르기는 돈다.
- `expired`: 끝났지만 작업 파일이 지워졌다(`REVIEW_TTL_DAYS`, 기본 7일). 다시 제출하면 판정 캐시로 빨리 끝난다.
- `failed`: 1차 거르기가 3번 실패 등 — `error` 에 이유. 일부 Opus 묶음만 실패한 경우는 `done` 이고 그 항목들이 `unjudged`.
- `cost_usd`: Opus(`claude -p` 의 `total_cost_usd`) 몫만, 캐시에서 온 판정은 0. Qwen4 는 로컬이라 0.
- `counts`: 판정한 후보(= `same_as` 가 `null` 인 항목) 기준. `cached` 는 그중 판정 캐시에서 온 수,
  `propagated` 는 아래 `taxon_dict` 퍼뜨리기로 더 고친 자리 수 (0.3.25).

**후보 신호 (`signal`)**

- `consistency` (모든 profile): 문서 안에 한 번만 나오는 7자 이상 단어 ↔ 같은 문서에 3번 이상 나오는 닮은 단어
  (첫 글자 같음, 길이 차 ≤ 2, 유사도 ≥ 0.85), 어형 변화끼리는 제외.
- `taxon_dict` (0.3.25, profile 에 taxa 스냅샷이 있을 때 — 지금 `paleo`): Qwen4 가 쪽마다(텍스트만, 200자 이상인 쪽)
  학명으로 쓰인 단어를 뽑는다. 그중 스냅샷에 없는데 스냅샷 이름과 닮은(유사도 ≥ 0.75, 길이 차 ≤ 3) 속·상위 분류군 이름이
  후보가 되고, `cand` 는 그 스냅샷 이름이다. 빼는 것: 소문자로 시작, `-id`/`-ids`/`-ans` 같은 비공식 꼴, 바로 뒤에
  연도(저자명), 스냅샷 이름의 어형 변화, 이미 `consistency` 후보인 단어. 표(`Table`)·그림 블록 안은 보지 않는다.
  - **문서당 한 번 판정**: 같은 단어는 처음 나온 자리 하나만 후보로 판정한다. `applied` 면 문서의 다른 자리(같은 단어,
    텍스트 블록 안)에도 같은 교정을 넣고, 자리마다 항목을 하나씩 더한다 — `same_as` = 판정한 항목의 `items` 안 위치,
    `bbox` 는 `null`, 판정 필드는 판정한 항목과 같다. 되돌리기는 항목마다 `new_offset` 으로.
  - `needs_opus` 는 이 신호에서는 "스냅샷 이름이 같은 문서에 나옴 또는 유사도 ≥ 0.92" 이다 (학명은 거의 다 이탤릭이라
    `<i>`·학명 어미 규칙은 쓰지 않는다).

**항목 필드**

| 필드 | 뜻 |
|---|---|
| `page` | 0부터 |
| `offset` | `pages[page].markdown` (HTML 포함 원문) 안의 **유니코드 코드포인트** 위치 (Python `str` 인덱스, JS 라면 code point 기준으로 셀 것) |
| `n` | 그 쪽에서 `old` 가 몇 번째로 나오는지 (1부터, 단어 경계 기준) |
| `bbox` | 그 단어가 든 OCR 블록 `data-bbox` (쪽 0–1000 좌표). 없거나 좌표가 뒤집혀 있으면(0.3.27) `null` — 판정은 쪽 전체 이미지로 |
| `old` / `cand` | OCR 의 단어 / 같은 문서에 3번 이상 나오는 닮은 단어 |
| `italic` | 원본 HTML 에서 `<i>` 안 |
| `needs_opus` | 1차 거르기 결과와 상관없이 Opus 로 보냄 (3자 이상 전부 대문자, `<i>` 안, `paleo`: 대문자 시작 + 학명 어미) |
| `A` / `B` | 모델에게 보인 보기 순서 (후보마다 고정된 무작위) — 재현용 |
| `screen` / `screen_read` | Qwen4 답 (`A`/`B`/`NEITHER`/`NOT_VISIBLE`) 과 받아 적은 말 |
| `final` / `final_read` | Opus 답 (`A`/`B`/`NEITHER`/`REREAD`; 다시 읽기를 했으면 그 답 `A`/`B`/`NEITHER`/`NOT_VISIBLE`). 1차 거르기에서 끝났으면 `null` |
| `reread` | 쪽 전체 다시 읽기를 했는가 |
| `label` | 최종 판정: `ocr`(OCR 맞음) / `cand`(후보 맞음) / `NEITHER` / `NOT_VISIBLE` / `null`(판정 없음) |
| `new` | 바꿔 넣은(또는 넣을) 말. `applied` 일 때만 |
| `new_offset` | 고친 `markdown` 안의 위치 (`apply=true` 이고 `applied` 일 때) — 되돌리기용 |
| `status` | `applied` / `kept` / `unreadable` / `unjudged` / `stale` |

**판정 → status**

- 받아 적기 정리: 받아 적은 말에서 줄 끝 하이픈+줄바꿈, 모든 공백, 앞뒤 `. , ; : ( ) [ ] " '` 를 지운다. 발음 부호·대소문자·æ œ 는 그대로.
  정리한 말이 `old` 나 `cand` 와 정확히 같으면 A/B 답보다 받아 적은 쪽을 따른다(1차 거르기·Opus·다시 읽기 모두).
- `cand` → `applied`(`new` = `cand`, 대소문자만 다른 교정도 적용). `ocr` → `kept`.
- `NEITHER` → 정리한 받아 적기가 비지 않고 `<`·`&` 가 없고 `old`/`cand` 와 유사도 ≥ 0.6 이면 `applied`(`new` = 그 말),
  아니면 `unreadable`. 받아 적기가 둘 다와 유사도 < 0.6 이면 `NOT_VISIBLE` 로 본다.
- `NOT_VISIBLE` → `unreadable`. Opus 답이 없거나 깨졌으면(묶음 재시도 1회 뒤) → `unjudged`.
- 적용은 `pages[page].markdown` 의 `offset` 자리에 `old` 가 그대로 있을 때만. 아니면 `stale`(바꾸지 않음).
- 1차 거르기만으로 `kept` 가 된 것은 `final: null`. 1차 거르기의 "후보 맞음"은 적용하지 않는다 — 적용은 Opus 판정만.

### 속도·정지

- 처리 순서 `high` → `normal` → `backfill` (도판 kind 는 `normal` 취급). 같은 순위 안에서는 클라이언트 간 공평 분배.
- **백필 간격** `backfill_interval_s`: `priority=backfill` 인 Opus 호출(final·reread 항목 하나 = `claude -p` 한 번)을
  **워커 수와 관계없이 전체에서** N초에 한 번만 시작한다. claim UPDATE 안에서 원자적으로 검사. `high`·`normal` 과
  Qwen 1차 거르기는 간격을 받지 않는다. 바꾸기: `POST /tasks/worker/limit {"backfill_interval_s": N}`.
- 1차 거르기(screen)는 전체에서 한 번에 하나 — `/llm` 슬롯 2개 중 하나는 다른 클라이언트 몫.
  `priority=backfill` 이면 학명 추출·1차 거르기 요청마다 뒤에 `backfill_screen_pause_s`(기본 1초)를 쉬어 남은 슬롯도
  늘 차 있지 않게 한다(0.3.26). 백필 screen 이 도는 동안 들어온 `high`·`normal` 의 screen 은 그것이 끝날 때까지 기다린다.
- Claude 사용량 한도·로그인 오류: 그 항목은 시도로 세지 않고 큐로 돌아가며 **Claude 만** 멈춘다(`claude_paused_reason`;
  도판 작업(codex)은 계속). 해제는 호스트에서 원인을 고친 뒤 `POST /tasks/worker/resume`.
- 하루 상한: 아직 없음(P03 열린 것).
- `/llm` 요청 기록(`llm_requests.client_id`)에 1차 거르기는 `ocrserver-review` 로 남는다.

### 워커 쪽 (운영)

- 같은 호스트 워커(`scripts/figures_worker.py` 0.3.24+)가 처리한다. **`wrapper/review_rules.py` 를 워커 옆
  (`/srv/ocrserver/scripts/`)에 함께 복사**해야 한다 — 요청의 `review_version` 과 워커 규칙이 다르면 항목이 실패한다.
- `claude -p --model opus --output-format json --tools Read --allowedTools Read --strict-mcp-config
  --no-session-persistence --disable-slash-commands --setting-sources ""` — 호스트의 Claude Code 로그인을 쓴다.
  `CLAUDE_BIN`(기본 `~/.local/bin/claude`), `REVIEW_CLAUDE_TIMEOUT`(1800 s).
- 렌더는 워커에서(200 dpi; 크롭은 블록 전체 ≤1,100 px 또는 단어 줄 ±450 px 띠, 여백 12 px, 긴 변 1,568 px).
  wrapper 의 OCR 렌더 잠금과 겹치지 않는다.
- 작업 파일: wrapper `REVIEW_DIR`(`/review` = 호스트 `/mnt/disk1/ocrserver/review`, 워커는 `/srv/ocrserver/review`)
  `/<job_id>/` 에 `input.json`·`screen.json`·`final-*.json`·`reread-*.json`·`review.json`·`output.json`. 라이브 DB 에는
  잡·항목 행과 판정 캐시(`review_verdicts`)만. 크롭·프롬프트는 워커 작업 폴더 `figure_ws/<file_hash>/review/<job_id>/`.
- 학명 추출 답(0.3.26)은 워커 작업 폴더 `figure_ws/<file_hash>/review_taxa/<쪽 텍스트·프롬프트·TAXA_VERSION 해시>.json` 에
  남겨 다시 쓴다 — 같은 문서를 다시 검토하면 텍스트가 바뀐 쪽만 Qwen 에 묻는다. 지우는 TTL 은 없다(쪽당 1 KB 안팎).

### 환경변수 (0.3.24 추가)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `REVIEW_DIR` | `/review` | 잡별 작업 파일 |
| `REVIEW_TTL_DAYS` | `7` | 끝난 잡의 작업 파일 보관 (하루 한 번 정리). 판정 캐시는 지우지 않는다 |
| `REVIEW_BACKFILL_SCREEN_PAUSE` | `1.0` | 백필 1차 거르기의 `/llm` 요청 사이 쉼(초, 0.3.26). `/tasks/worker/limit` 값이 우선 |
| `REVIEW_BACKFILL_INTERVAL` | `60` | `backfill_interval_s` 의 기본값 (`/tasks/worker/limit` 로 바꾼 값이 우선, DB 에 남음) |
| `REVIEW_MAX_UPLOAD_MB` | `512` | multipart 필드 하나의 상한 |

---

## 환경변수 (wrapper 컨테이너)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `VLLM_URL` | `http://nginx:80` | vLLM 엔드포인트 |
| `VLLM_MODEL` | `chandra` | 모델명 |
| `OCR_CONCURRENCY` | `12` | wrapper의 in-flight semaphore. vLLM에 동시 전송할 최대 페이지 수 |
| `OCR_DPI` | `150` | PDF 렌더링 해상도 |
| `OCR_MAX_PAGE_PX` | `2200` | 페이지 longest side 픽셀 상한. 초과 시 비례 축소 (vLLM `max_model_len` 보호) |
| `OCR_TEMPERATURE` | `0` | 첫 읽기의 temperature (0.3.29, devlog 074). 다시 읽기는 0.3 → 1.0 고정 (0.3.30) |
| `OCR_REMOTE_BACKENDS` | (빈 값) | 다른 서버의 OCR backend, JSON 목록 `[{"name","url","key","model","label","slots"}]`. 로컬이 차면 쓴다 (0.3.31, devlog 076) |
| `OCR_MAX_TOKENS` | `0` | 한 번 읽을 때 출력 한도. 0 이면 보내지 않아 chandra 문맥(18,000)에서 그림을 뺀 나머지 전부 (0.3.30) |
| `OCR_RESUME_MAX_ATTEMPTS` | `3` | 기동 시 `processing` job 을 재개(resume)하는 최대 횟수. 초과하면 `failed` (`resume aborted: ...`) — 렌더 중 프로세스가 죽는 PDF 가 무한 재시작 루프를 만들지 않게 (0.2.7, devlog 044) |
| `OCR_BACKENDS` | `chandra-a,chandra-b` | health 프로브 대상 backend 컨테이너명(쉼표 구분) |
| `OCR_BACKEND_PORT` | `8000` | 각 backend의 health 포트 |
| `OCR_PER_BACKEND_CONCURRENCY` | `6` | backend 1개당 동시성. 사용 가능 슬롯 = `min(OCR_CONCURRENCY, alive × 이 값)`, 이를 활성 클라이언트 수로 나눈 것이 `recommended_concurrency` |
| `DB_PATH` | `/data/ocrserver.db` | SQLite 파일 경로 |
| `PDF_DIR` | `/data/pdfs` | 업로드 PDF 보관 디렉토리 |

## 제약 사항

- Job 메타데이터·페이지 결과는 SQLite(`DB_PATH`)에 영속 저장됨. wrapper 컨테이너 재시작 후에도 조회 가능
- wrapper 재시작 시 DB에 `processing`으로 남은 job은 시작 시 자동 재개된다 (`ok`인 페이지는 건너뛰고 실패/미완 페이지만 다시 렌더)
- **인증 없음** — 내부망 전용. 외부 노출 시 별도 인증 레이어 필요. `client_id`는 단순 식별자이며 검증되지 않음
- 502/503 오류 시 자동 재시도 (5s → 15s → 30s → 60s, 최대 4회)
