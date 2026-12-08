# 063 LLM 전환: vLLM Qwen3-32B-AWQ → llama.cpp Qwen4-35B-A3B Q4_K_M + MTP, llmwrapper 가 JSON 스키마 추가

2026-12-08 02:45 UTC 배포. 062 벤치 결과에 따른 사용자 결정
("llama.cpp 로 바꾸고 모델은 NVMe, PLE 는 RAM 고정, llmwrapper 에 JSON 스키마").

## 바뀐 것

### `llm` 서비스 (docker-compose.yml)

- 이미지: `ghcr.io/ggml-org/llama.cpp@sha256:7f8c400f…` (server-cuda, build 13024, commit 2ed8d0971).
  062 에서 측정한 바로 그 이미지를 digest 로 고정했다. `:server-cuda` 태그는 매일 바뀐다.
- 모델: Q4_K_M 3개 shard + MTP 사이드카(Q8_0)를 NVMe `/srv/ocrserver/models/qwen4-35b-a3b/` 에 둔다 (34.9GB, cmp 로 검증).
  원본은 HDD `/mnt/disk1/llm_models/qwen4-35b-a3b/` 에 그대로 있다.
- 실행 인자:
  ```
  -m Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf --alias qwen -ngl 999
  -c ${LLM_CTX:-65536} -np ${LLM_PARALLEL:-4} --jinja
  --lazy-mode off --load-mode none
  --spec-type draft-mtp -md mtp-Qwen4-35B-A3B-Q8_0.gguf --spec-draft-n-max 2
  --metrics --host 0.0.0.0 --port 8000
  ```
  - `--lazy-mode off`: PLE n-gram 테이블(IQ4_NL 11.5GB)을 디스크에서 그때그때 읽지 않고 상주시킨다.
  - `--load-mode none`: mmap 을 쓰지 않는다. 이 빌드에는 `--no-mmap` 이 없어서 첫 기동이 `invalid argument` 로 재시작을 반복했다 → 고침.
    mmap 이 아니므로 page cache 가 밀려도 PLE 가 쫓겨나지 않는다.
  - 슬롯 4개 × 16,384 토큰. 이전 vLLM `max-model-len 16384` 와 같다.
- `--alias qwen` 으로 클라이언트가 쓰던 모델명을 유지한다.
- healthcheck 는 그대로 `curl -f /health`. `start_period` 는 1800s → 900s.
- 기동 약 90초. VRAM 27.1GB(GPU 1, 이전 vLLM 29.9GB), 호스트 RAM 약 +13GB.
- `.env` 의 `LLM_GPU_UTIL` / `LLM_MAX_MODEL_LEN` 은 이제 쓰지 않는다 (남겨 둠). `LLM_GPU` 는 그대로 쓴다.

### llmwrapper (ocrwrapper 0.3.19)

- `wrapper/llm_schemas.py`: 알려진 클라이언트 프롬프트 세 가지에 `response_format: {"type": "json_schema", …}` 를 붙인다.
  - 프롬프트는 마지막 user 메시지의 첫 줄로 식별한다.

  | 프롬프트 첫 줄 | 스키마 이름 | 제약 |
  |---|---|---|
  | `You are parsing the REFERENCES` | `references` | 배열, `minItems 1`, 항목마다 9필드 required (authors 는 `{family, given}`, type 은 enum) |
  | `You are extracting bibliographic metadata` | `metadata` | 객체, 14필드 required (doc_type / confidence enum, needs_visual_review boolean) |
  | `You are de-duplicating bibliographic references` | `dedup_groups` | 정수 배열의 배열, 둘 다 `minItems 1` |

  - 붙이는 조건: `chat_template_kwargs.enable_thinking` 이 명시적으로 `false` 일 때만.
    Qwen4 는 기본이 thinking 이고, thinking 중에 문법을 걸면 reasoning 토큰까지 묶인다. 세 프롬프트는 모두 thinking off 로 온다.
  - 요청에 `response_format` 이 이미 있으면 그대로 둔다.
  - DB 의 `request_json` 에는 실제로 보낸 본문(스키마 포함)이 기록된다.
  - `.env LLM_JSON_SCHEMA=0` 이면 끈다.
- `/api/services` 의 `_meta.llm_model`: compose 명령의 첫 인자가 GGUF 경로이면 shard 접미사를 뗀 파일명으로 보여 준다 (`Qwen4-35B-A3B-Q4_K_M`).
- 테스트: `wrapper/tests/llm_schemas_check.py`.
  - 합성 케이스만 돌리거나, 로컬 벤치 파일(`work/`, git 밖)을 인자로 주면 76건 전부의 분류를 확인한다.

### 기타

- `mode-llm.sh` 의 안내 문구 갱신.
- CLAUDE.md, docs/ENDPOINTS.md, docs/WRAPPER_API.md 갱신.

## 배포 후 확인 (실제 경로: nginx → llmwrapper → llama.cpp)

062 벤치 76건을 `http://localhost:8080/llm` 으로 그대로 보냈다. 클라이언트처럼 `response_format` 없이 보냈다.

| | meta | refs | sum_ko | dedup |
|---|---|---|---|---|
| tok/s (요청 전체) | 78.1 | 79.4 | 70.5 | — |
| JSON 정상 | 32/32 | 24/24 | — | 8/8 |
| 32B 와 일치 | 80.6% | 93.6% | — | 8/8 |

- llmwrapper 가 refs 24, meta 32, dedup 8 에 스키마를 붙였다. sum_ko / thinking 12건에는 붙이지 않았다.
- refs 출력은 062 의 전체 스키마 실행과 100% 같다. 빈 배열 0건.
- thinking off 요청에 reasoning 이 섞인 경우 0건. thinking on 4건은 reasoning_content 가 정상으로 나왔다.
- 이전(32B-AWQ, 같은 76건): meta 19.0, refs 21.6, sum_ko 19.5 tok/s.

## 되돌리기

- `docker-compose.yml` 의 `llm` 블록을 이전 커밋으로 되돌려 `/srv/ocrserver/` 에 복사한다.
- 그다음 `docker compose --profile llm up -d --no-deps llm` 을 실행한다.
- `honestjung/vllm-openai:0.20.2-p1` 이미지와 HDD `hf_cache` 의 Qwen3-32B-AWQ 는 남겨 두었다.
- 스키마 추가만 끄려면 `.env LLM_JSON_SCHEMA=0` 을 넣고 llmwrapper 를 `--no-deps` 로 다시 띄운다.

## 남은 것

- NVMe 루트 사용률 85% → 92% (남은 공간 38GB). 정리 후보:
  - 안 쓰게 된 vLLM 이미지
  - docker build cache 84GB
- meta 프롬프트 보강(language 형식, 저널명 추론 금지)은 클라이언트 쪽 일이다 (062 참조).
- **`/no_think` 접미사(Qwen3 방식)는 Qwen4 에서 먹히지 않는다.** "Say OK. /no_think" → 답은 "OK" 지만 reasoning 164자가 따로 나왔다.
  최근 5,000건 중 이 방식은 수동 테스트 몇 건뿐이다. 실제 클라이언트 요청은 모두 `chat_template_kwargs.enable_thinking=false` 를 보낸다.
- wrapper 0.3.19 는 12-08 에 Hub 로 push 했다 (digest `9e5d2428…`, 운영 컨테이너 이미지와 같음).
