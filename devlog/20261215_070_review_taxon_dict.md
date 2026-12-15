# 070 — OCR 검토 `taxon_dict` 신호: Qwen4 학명 추출 × SCODA 스냅샷 (wrapper·워커 0.3.25)

069의 후보 신호(문서 안 일관성)만으로는 한 번만 나오거나 글자가 많이 달라진 학명 오독이 남았다
(PaperMeister devlog 149: `Apatolithicas`, `Beaughterops` …). 사용자 제안: Qwen4가 문맥으로 학명인 단어를 뽑고, SCODA로 교차 확인.

## 무엇을

- **`taxon_dict` 신호** (`review_rules.taxon_candidates`, profile 에 `taxa` 가 있을 때 — 지금 `paleo`):
  1. 워커가 쪽마다(200자 이상) Qwen4에 텍스트만 보내 학명으로 쓰인 단어를 `{genus, species, higher}`로 받는다
     (`TAXA_PROMPT`, 온도 0, thinking 끔). 맞고 틀림은 묻지 않는다.
  2. 속·상위 이름 중 스냅샷에 없는데 스냅샷 이름과 닮은 것(유사도 ≥ 0.75, 길이 차 ≤ 3)이 후보, `cand` = 그 이름.
     소문자 시작, `-id/-ids/-ans…`, 뒤에 연도(저자), 어형 변화, 이미 `consistency` 후보인 것은 뺀다.
  3. 문서당 한 번 판정(첫 자리). `applied` 면 wrapper 가 같은 단어의 다른 자리에도 넣고 자리마다 항목을 더한다(`same_as`).
  4. `needs_opus` = 스냅샷 이름이 문서에 나옴 또는 유사도 ≥ 0.92. 이탤릭·학명 어미 규칙은 이 신호에 쓰지 않는다(학명은 거의 다 이탤릭).
- **스냅샷**: `scripts/review_taxa_snapshot.py --mcp <SCODA MCP URL> --out /srv/ocrserver/review_taxa --name scoda-20261215`
  → SCODA 11개 패키지(trilobita 0.3.13 외) 29,431개 이름. repo 에는 넣지 않는다. 워커 `REVIEW_TAXA_DIR`.
- **버전**: `FILTER_VERSION` f1 → f2, `review_version` = `j1/f2/default@1+paleo@1/scoda-20261215`.
  캐시 키(판정 버전 + profile id)는 그대로 → 0.3.24 판정 재사용. 스냅샷 이름은 후보 쪽이라 캐시 키에 넣지 않는다.
- `find_candidates` 의 후보 만들기를 `_candidate()` 로 분리(파일럿 대조 6편 54개 그대로).

## 파일럿 (pmserver 검토 24편, 533쪽)

- Qwen4 추출 쪽당 1.5초. 속 821 · 상위 400 · 종소명 661개(종소명은 스냅샷에 없어 미사용). 스냅샷에 있는 것 296.
- 거른 뒤 후보 348개(20편). Qwen4 1차: OCR 맞음 195 / 사전 이름 맞음 78 / 둘 다 아님 72 / 안 보임 3.
- **348개 전부 Opus**(API 환산 $4.26, 650 s): 고침 132 · 유지 214 · 못 읽음 2.
  - 고침의 약 57개는 Opus 받아 적기(사전에 없는 이름): `Mosaursus→Mosasaurus`, `Oreochretes→Orconectes`, `Cladopora→Cladocera`,
    `Phyllipsastrea→Phillipsastrea`. 크롭을 직접 본 5건 모두 Opus가 맞음(`Priapulis caudatis` 는 인쇄 자체가 오식).
  - Qwen4 "OCR 맞음" 195 중 Opus가 고친 것 7, 그중 2는 강제 규칙이 잡는다 → 라우팅 확정. Qwen4 "사전 이름 맞음" 78 중 13을
    Opus가 뒤집음 → 적용은 Opus 판정만(069 그대로).
- 놓친 예: `Apatolithicas` 잡힘. `Beaughterops`(Bearriverops 가 스냅샷에 없음), `kentren`·`latissus`(종소명·일반어)는 남는다.

## 확인 (임시 wrapper :8098 + 수동 워커)

- 0454e815(17쪽 lichid): 후보 100(consistency 53 + taxon_dict 47), 고침 46 + 퍼뜨림 34, `new_offset` 전부 일치, API 환산 $1.07,
  screen 190 s (학명 추출 포함).
- 처음 돌릴 때 final 4묶음이 "review rules mismatch" 로 실패 — 앞 시험에서 `kill` 이 `env` 만 죽여 살아 있던 내 수동 워커 2개(옛 규칙)가
  가져간 것. 워커의 버전 검사가 의도대로 막았다. 정리 후 `/tasks/review/{id}/resume?retry_errors=true` 로 재개 → 다시 마무리까지 정상.

## 남은 것

- 사전에 없고 닮은 이름도 없는 깨진 학명(`Richinogea` 등)과 최근 기재 속: 이미지 받아 적기 판정(새 방식) — 다음 과제.
- 종소명: 스냅샷에 종 단위가 없다.
