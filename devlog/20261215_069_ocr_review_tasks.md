# 069 — OCR 검토 `/tasks/review` (wrapper 0.3.24, 워커 0.3.24) · `/figures` → `/tasks`

PaperMeister P03(`devlog/20261215_P03_OCR_Review_Design.md`, main 3994d2c)의 ocrserver 쪽 구현.
계약은 `docs/WRAPPER_API.md` "OCR 검토 API" 절.

## 무엇을

- **경로 이름 `/tasks/…`**: `figures.py` 의 모든 `/figures…` 라우트를 `_route()` 로 등록해 `/tasks…` 로도 받는다
  (`/api/figures` → `/api/tasks`, `/internal/figures/*` → `/internal/tasks/*`). 옛 이름은 별칭. 테이블·응답·워커 스크립트
  이름은 그대로. nginx 두 설정에 `location /tasks`(500m, 300 s, request buffering off).
- **`review` kind**: `POST /tasks/review`(multipart: file, ocr_json, client_id, apply, priority, profile),
  `GET /tasks/review/{job_id}`. 새 모듈 `wrapper/review.py`(입구·단계 결과 저장·후속 항목·마무리·캐시),
  `wrapper/review_rules.py`(규칙 — 표준 라이브러리만, wrapper 와 워커가 같은 파일을 쓴다).
- **단계 항목**: `figure_items.phase` = `screen`(문서당 1, Qwen4) → `final-k`(20건씩, `claude -p`) →
  `reread-…`(REREAD 5건씩). wrapper 가 결과를 받으면 다음 단계 항목을 만들고, 대기·처리 중이 없으면 마무리
  (`review.json`, apply 면 `output.json`, `review_verdicts` 캐시 기록).
- **판정 캐시** `review_verdicts`: 키 = sha256(pdf_sha256|page|old|cand|n|judge_version|profile id)[:32].
  `review_version` = `j1/f1/<profile id>` — 판정 버전과 거르개 버전을 나눴다.
- **profile**: `default`(일반 문서: 대문자 3자+, `<i>` 안 → needs_opus) / `paleo`(default + 학명 어미). 기반 체인 구조라
  나중에 세분 가능(`paleo.trilobite` 같은 것은 `base: "paleo"` 로 얹는다).
- **claim 규칙**(모두 claim UPDATE 안에서 원자적, 이름 붙은 파라미터):
  - 순위 high → normal → backfill (`figure_items.priority`, 도판 kind 는 NULL = normal).
  - screen 은 전체에서 동시에 1개.
  - final/reread 는 Claude 정지 중이면 안 잡고, backfill 이면 마지막 backfill final/reread claim 뒤
    `backfill_interval_s`(기본 60, `/tasks/worker/limit`) 가 지나야 잡는다.
- **Claude 만 멈추기**: 워커가 `{"status": "fatal", "engine": "claude"}` 를 보내면 `figure_worker.claude_paused_*` 만
  설정 — codex 도판 작업은 계속. `/tasks/worker/resume` 이 둘 다 푼다. GET 은 이때 `deferred` + `retry_after`.
- **`llm_requests.client_id`**(`X-Client-ID`): 1차 거르기는 `ocrserver-review`.
- **워커**: review 항목은 codex 를 쓰지 않는다. 렌더(200 dpi, pypdfium2)는 워커에서 — wrapper `_pdf_lock` 과 무관.
  Qwen 은 `$WRAPPER_URL/llm/v1/chat/completions`, 온도 0·thinking 끔·json_object, 실패 시 10 s 간격 3번.
  Opus 는 `claude -p --model opus --output-format json --tools Read --allowedTools Read --strict-mcp-config
  --no-session-persistence --disable-slash-commands --setting-sources ""`, 프롬프트는 stdin, 이미지는 작업 폴더의 PNG 경로.
  답 JSON 이 깨지거나 빠지면 첫 시도는 failed(재시도), 두 번째부터는 있는 것만 done(빠진 것은 unjudged).
  review 항목 뒤에는 `min_interval_s`(codex 용) 대신 2 s 만 쉰다.
- 작업 파일은 HDD: wrapper `/review` = `/mnt/disk1/ocrserver/review`, 하루 한 번 `REVIEW_TTL_DAYS`(7) 지난 것 정리.

## 확인 (임시 wrapper 컨테이너 :8098 + 수동 워커, 라이브 DB 와 별개)

- 파일럿 대조: `find_candidates` 가 PaperMeister `textlayer_fix` 파일럿 로직과 최근 OCR 6편에서 같은 후보(54개).
- 실제 9쪽 논문(paleo, high): 후보 4 → screen 5.3 s → final 1묶음 7 s(Opus, $0.057) → applied 2
  (`EEFFELLITHUS→Eiffellithus`, `Braarודosphaera→Braarudosphaera`), kept 2. `new_offset`·`ocr.review` 확인.
- 같은 요청 → `reused: true`. 공백만 바꾼 JSON + apply=false → 새 잡이지만 4개 모두 캐시, Opus 0회·$0.
  profile=default → 다른 `review_version`, 캐시 안 씀(다시 판정, $0.057).
- claim 게이트(가짜 워커·가짜 결과): screen 동시 1, backfill 간격 3600 이면 두 번째 backfill final 거부, high 는 통과,
  Claude fatal → final 거부·GET `retry_after`, resume 뒤 high final 먼저, 간격 0 이면 backfill 통과. `/figures/jobs`·`/tasks/jobs` 둘 다 200.
- `claude -p` 플래그 조합(`--setting-sources ""` 포함)이 이 CLI(2.1.347)에서 OAuth 로그인 그대로 동작.

## 남은 것

- 하루 상한(P03 열린 것) — 아직 없음.
- 호스트 `claude` 는 사용자 개인 claude.ai 계정 로그인이다. 백필 규모(1분 간격 ≈ 18일)를 그 구독으로 돌릴지 확인 필요.
