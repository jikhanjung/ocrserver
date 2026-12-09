# 064 llmwrapper 가 LLM 응답의 `model` 을 실제 모델명으로 (ocrwrapper 0.3.20)

2026-12-09 배포. 사용자 요청: "LLM 응답 줄 때 모델명도 주면 좋겠다".

## 배경

- 클라이언트는 `"model": "qwen"` 으로 요청하고, llama-server 는 `--alias qwen` 이라 응답의 `model` 도 `qwen` 이었다.
- 그래서 응답만 보고는 Qwen3-32B-AWQ(12-08 이전)인지 Qwen4(063 이후)인지 알 수 없었다. DB `llm_requests.model` 도 마찬가지였다.

## 바뀐 것 (`wrapper/main.py`, role=llm)

- `_llm_model_name()`: 백엔드의 `GET /props` 에서 `model_path` 를 읽어 GGUF 파일명에서 shard 접미사를 뗀 이름을 쓴다 (`Qwen4-35B-A3B-Q4_K_M`).
  - 결과는 5분 동안 캐시한다.
  - 실패하면(예: `/props` 가 없는 vLLM 백엔드) 직전 값을 쓰고, 그것도 없으면 응답을 건드리지 않는다.
- 비스트리밍: 응답 JSON 의 `model` 을 그 이름으로 바꾼다.
- 스트리밍: SSE `data:` 청크마다 `model` 을 바꾼다.
- OpenAI 가 별칭(`gpt-4o`)으로 요청받으면 날짜 붙은 id(`gpt-4o-2024-08-06`)로 답하는 것과 같은 방식이라, 표준 클라이언트와 충돌하지 않는다.
  요청 쪽 별칭 `qwen` 은 그대로 받는다.
- DB `llm_requests.model` 에도 실제 모델명을 기록한다. 요청 본문의 `qwen` 은 `request_json` 에 그대로 남는다.
- `.env LLM_REPORT_MODEL=0` 이면 끈다 (이전 동작).
- `_meta.llm_model` 의 GGUF 이름 처리도 같은 함수(`_gguf_model_name`)를 쓴다.

## 확인

- 임시 llmwrapper 컨테이너(같은 compose 네트워크, 임시 DB)에서 확인했다.
  - 비스트리밍 / 스트리밍 모두 `model: Qwen4-35B-A3B-Q4_K_M`.
  - 답 내용은 그대로.
  - DB 행 2개 모두 실제 모델명으로 기록.
- 배포 후 nginx 경로 `/llm/v1/chat/completions` 에서도 같은 결과.
- wrapper / llmwrapper `/healthz` 0.3.20.
- 0.3.20 은 12-09 에 Hub 로 push 했다 (digest `6b0aca64…`, 운영 컨테이너 이미지와 같음).
