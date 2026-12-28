# 080 — 임베딩 서비스 (Qwen3-Embedding-4B, GPU 1) · 엔진 멈춤과 감시 · review 가 52분 멈춘 이유

2026-12-25 ~ 12-28. PaperMeister 의 하이브리드 검색에 쓸 임베딩을 이 서버 GPU 1 에서 낸다. wrapper 코드는 바뀌지 않았다.
compose 서비스 하나, nginx 경로 하나, 감시 스크립트 하나다.

## 1. 구성

- compose `embed` (`profiles: [embed]`, 따로 켠다: `docker compose --profile embed up -d embed`).
  - 이미지는 chandra 이미지 `honestjung/ocrserver:0.1.2` 를 다시 쓴다. 같은 vLLM 0.21.0 이고, upstream vLLM 이미지(32 GB)를 새로 받지 않으려고다. 당시 루트 디스크가 90% 였다.
  - 모델: HDD `/mnt/disk1/llm_models/qwen3-embedding-4b` (rev `5cf2132a`, sha256 확인), `HF_HUB_OFFLINE=1`.
  - GPU `${EMBED_GPU:-1}`, `--gpu-memory-utilization ${EMBED_GPU_UTIL:-0.22}`. GPU 1 사용량이 34.0 → 44.1 GB (+10.1 GB).
  - `--runner pooling --dtype float16 --scheduling-policy priority --hf-overrides '{"is_matryoshka": true}'`.
    로컬 경로로 읽으면 Matryoshka 정보가 없어 `dimensions` 요청이 400 이 난다. override 로 1024 차원을 받는다.
- nginx (`nginx.llm.conf`, `nginx.ocr.conf`): `location /embed/` → 앞부분을 떼고 `embed:8000`. 인증 없음(`/ocr`·`/llm` 과 같음).
- Turing(RTX 8000)에서도 vLLM 이 문제없다. chandra 가 이미 같은 버전으로 돈다. fp16 결과는 CPU bf16 기준과 cosine 0.99982–0.99990.

## 2. 측정 (시험, 12-25)

- 처리량: GPU 1 을 Qwen 과 나눠 쓰며 약 4,800 토큰/초. 1,700자 조각 하나가 약 693 토큰.
- 질의 지연: 한가할 때 25–55 ms. 백필 중에는 priority 없이 13–24초였다. 백필에 `"priority": 10`을 붙이고 `--max-num-batched-tokens 2048` 로 하자 0.46–0.92초.
  묶음을 8192 로 늘리면 1.5–2.9초라 2048 을 택했다.
- review 에 주는 영향: 전속력 백필이면 review 가 시간당 1,744 → ~990건, 건당 3.4 → 7.6초. 그래서 백필은 PaperMeister 쪽이 스스로 늦춘다.
  한 번에 요청 1개(32개 묶음), 요청마다 걸린 시간만큼 쉰다(k=1.0). 12-25 15:13 UTC 기준 review 는 시간당 1,365건, 4.05초, 31.5 토큰/초(−19%).
  임베딩은 약 1,630 토큰/초, 문서 16,925편 완료 예상 12-29~30.
- GPU 1 기준 사용률(embed 꺼짐): 1분 82%, 5분 76.8%, 15분 76.1%, ~212 W.

## 3. 엔진이 죽고, 그다음엔 멈췄다 (12-25)

- 17:30:27, 17:35:07 UTC: ~6K 토큰 입력을 나눠 처리(chunked prefill)하던 중 `CUDA error: an illegal memory access`로 엔진이 죽었다.
  같은 시각 8,193 토큰 입력은 400 을 받고 있었다.
- 세 번째로 뜬 엔진은 17:37 부터 멈췄다. `/health` 는 200 이었지만 요청에 답하지 않았고, GPU 메모리를 잡은 채였다.
  그동안 18–21 UTC review 가 건당 6.0초, 14.4 토큰/초로 느려졌다.
- 21:11 UTC 고침: `--max-model-len 2048 --no-enable-chunked-prefill --no-enable-prefix-caching`. 2048 토큰을 넘는 입력은 400 이다.
  PaperMeister 는 `truncate_prompt_tokens: 2000` 을 보내고, 띄어쓰기 없는 긴 글은 64자마다 끊는다.
  확인: 32개(27,145 토큰) 6.7초, 질의 48 ms, 긴 입력 400. 21:32 UTC 백필 재개 뒤 오류 없음.

## 4. 감시 (12-26)

- Docker 는 unhealthy 컨테이너를 스스로 재시작하지 않고, `/health` 는 엔진이 멈춰도 200 이다.
- healthcheck 를 실제 임베딩 한 단어로 바꿨다 (`curl -m 20`, interval 60s, timeout 25s, retries 3, start_period 300s).
- `scripts/embed_watchdog.sh` (라이브 `/srv/ocrserver/embed-watchdog.sh`): `running unhealthy` 일 때만 마지막 health 로그 3줄을 남기고 `docker restart -t 30`.
  멈춰 둔 것이나 시작 중인 것은 건드리지 않는다. 사용자 crontab `*/2 * * * *`, 로그 `/srv/ocrserver/data/embed-watchdog.log`.
- 시험: 새로 만든 뒤 90초 만에 healthy. health 가 늘 실패하는 더미 컨테이너로 재시작까지 확인했다. 12-28 까지 실제로 재시작한 일은 없다.

## 5. review 가 52분 멈춘 이유 (12-28, 고치지 않음)

- 12-28 01:32–02:24 UTC 에 review claim 이 없었다. 원인은 임베딩도 로그인도 아니었다.
- 같은 클라이언트가 01:30:17 에 낸 panels 작업(68항목, 평균 468초, 27개가 600초 예산을 다 씀)이 01:31:42 에 낸 review 작업보다 먼저였다.
  `_pick_queued` 는 우선순위 → 마지막 완료가 오래된 클라이언트 → 그 클라이언트 안에서 오래된 작업 순이다. 우선순위가 둘 다 normal 이라 워커 10개가 panels 를 먼저 비웠다.
- 늦어질 뿐 잃는 것은 없어서 그대로 두기로 했다(사용자). 바꾼다면 PaperMeister 가 review 에 `priority: high` 를 보내거나, wrapper 가 같은 우선순위에서 review 를 도판보다 앞에 둔다.
