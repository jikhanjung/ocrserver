# 071 — 검토 백필의 `/llm` 쉼 · 학명 추출 답 재사용 (wrapper·워커 0.3.26)

070 의 학명 추출로 1차 거르기(screen)가 문서당 평균 +50초 길어졌다. 백필 1만여 편이면 `/llm` 슬롯 하나를 9~10일 거의 계속
쓴다. 사용자 결정(12-15): 백필 요청 사이에 쉬고, 추출 답은 저장해 다시 쓴다.

## 무엇을

- **`backfill_screen_pause_s`** (`figure_worker` 열, 기본 env `REVIEW_BACKFILL_SCREEN_PAUSE`=1.0, `/tasks/worker/limit` 로 변경,
  소수 허용). 워커가 claim 응답의 `worker` 에서 읽어, `priority=backfill` 항목의 학명 추출·1차 거르기 요청마다 뒤에 쉰다.
  요청이 1.2~1.5초라 1초면 슬롯 점유가 절반 남짓. `high`·`normal` 은 쉬지 않는다.
- **학명 추출 답 재사용**: 워커가 쪽마다 `figure_ws/<file_hash>/review_taxa/<sha256(TAXA_VERSION, 프롬프트, 쪽 텍스트)>.json`
  에 저장하고 있으면 다시 쓴다. `review_rules.TAXA_VERSION`(`t1`) — 프롬프트·모델을 바꿀 때 올린다. 판정 캐시와 합쳐, 바뀌지
  않은 문서를 다시 검토하면 Qwen·Opus 둘 다 거의 안 부른다.

## 확인 (임시 wrapper + 수동 워커, 8쪽 문서)

- A (backfill, 쉼 1초): 학명 추출 8 + 1차 거르기 11 요청, screen 54.7초.
- B (마지막 쪽 텍스트만 바꿔 high): 추출 1쪽만 새로 묻고 7쪽 재사용, 후보 11개 모두 판정 캐시 → Opus 0회, screen 1.7초.

## 남은 것

- 백필 screen 이 도는 동안 들어온 `high` screen 은 기다린다(screen 동시 1). 큰 문서(137쪽)는 쉼 포함 수 분. 문제가 되면
  `high` 가 백필 screen 과 동시에 돌 수 있게 하는 것을 검토.
