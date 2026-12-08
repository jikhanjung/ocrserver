# 062 Qwen4-35B-A3B 실측: llama.cpp Q4_K_M + MTP + json_schema 가 후보, Strata 는 보류

벤치만 함, 운영 변경 없음 (2026-12-07 ~ 12-08). 061 의 후속.
결론: **llama.cpp + Q4_K_M + MTP + 작업별 json_schema** 가 현재 Qwen3-32B-AWQ 대비 약 4배 빠르고 품질은 같은 수준.
GPU 1 의 llm 할당(약 30GB) 안에 들어감. Q8 / UD-Q6 는 이득이 없고, Strata 는 Turing 버그와 JSON 강제 미지원으로 보류.

## 벤치 구성

- 샘플 76건 (로컬 `work/qwen4_bench/`, gitignore — 실제 클라이언트 프롬프트 포함):
  - 운영 llmserver 트래픽에서 프롬프트 크기별로 고름: refs 24, meta 32 (비라틴 8), dedup 8
  - 한국어 요약 sum_ko 8, thinking 켠 meta_think 4
- `bench.py`: 순차 재생, temperature 0. `compare.py`: 32B 출력을 기준으로 JSON 유효성과 필드 일치율.
  - meta: title, authors, year, journal, volume, issue, pages, doi, doc_type, language
  - refs: 항목 수 + 항목별 authors, year, title, container, volume, pages, doi
- 기준: 현행 `llm` (vLLM, Qwen3-32B-AWQ, GPU 1).
- llama.cpp: `ghcr.io/ggml-org/llama.cpp:server-cuda`, `-c 32768 -np 2 --jinja`.
  MTP 는 `--spec-type draft-mtp -md mtp-…-Q8_0.gguf --spec-draft-n-max 2`.
- 모델: ggml-org GGUF Q4_K_M / Q8_0, Unsloth UD-Q6_K_XL, Strata Ultra (.strata).
- 측정 중에는 llm 을 내렸다가 스크립트가 끝나면 복구. Q8 2-GPU 측정 때만 chandra-a 도 내림.

## 속도 (생성 토큰 / 요청 전체 시간, tok/s)

| 구성 | meta | refs | sum_ko | VRAM |
|---|---|---|---|---|
| Qwen3-32B-AWQ (vLLM, 현행) | 19.0 | 21.6 | 19.5 | ~30GB (할당) |
| Q4_K_M, GPU 1 | 59.3 | 58.0 | 61.1 | 21.2GB |
| Q4_K_M + MTP | 79.3 | 77.8 | — | 22.8GB |
| **Q4_K_M + MTP + json_schema** | **79.2** | **78.2** | **71.4** | 22.9GB (lazy auto) / 26.1GB (`--lazy-mode off`) |
| Q8_0, 2 GPU (+MTP) | 캐시 문제로 왜곡 | | | 19.1 + 19.7GB |
| UD-Q6_K_XL + MTP (`--lazy-mode off`) | 82.6 | 81.4 | 69.7 | 34.7GB |
| Strata Ultra (Turing 우회 모드) | 7.9 | 27.3 | 9.6 | 33.2GB |
| Strata UD-Q6_K_XL (GGUF 빌드) | 79.9 | 108.2 | 65.4 | 36.1GB |

- llama.cpp Q4 는 생성 ~77 tok/s, MTP 를 켜면 ~110 tok/s (draft 채택률 0.68–0.85). prefill 은 ~1,700 tok/s.
- Q8 은 캐시가 데워진 상태에서도 생성 ~74 tok/s 로, Q4 보다 빠르지 않음.
- 로드 시간: Q4 87s, Q8 2-GPU 148s. UD-Q6 를 HDD 에서 처음 읽을 때는 789s.

### PLE lazy-load 와 HDD

- ggml-org GGUF 는 기본값 `--lazy-mode auto` 에서 PLE n-gram 테이블(IQ4_NL 11.5GB)을 디스크에서 필요할 때 읽는다.
- 모델이 HDD(`/mnt/disk1`)에 있으면 page cache 상태에 따라 속도가 몇 배씩 바뀐다.
  - Q8 측정 중 다른 다운로드가 캐시를 밀어내자 prefill 이 40–80 tok/s 로 떨어졌다.
  - `cat > /dev/null` 로 캐시를 다시 채우면 회복.
  - mq-deadline 스케줄러라 ionice 는 효과 없음.
- **운영에서는 `--lazy-mode off`(PLE 를 RAM 에 고정) 또는 모델을 NVMe 에 둘 것.**

## 품질 (32B 출력과의 일치)

| 구성 | refs JSON 정상 | refs 필드 | meta JSON 정상 | meta 필드 | dedup |
|---|---|---|---|---|---|
| Q4_K_M | 21/24 | 96.0% | 30/32 | 80.3% | 7/8 |
| Q4_K_M + MTP | 21/24 | 95.6% | 30/32 | 81.3% | 7/8 |
| Q8_0 2 GPU | 23/24 | 92.7% | 32/32 | 81.2% | 8/8 |
| Q4 + MTP + json_schema (배열 타입만) | 24/24 | 96.2% | 32/32 | 80.6% | 8/8 |
| **Q4 + MTP + json_schema (refs 전체 스키마)** | **24/24** | **93.6%** | — | — | — |
| UD-Q6_K_XL + MTP + json_schema | 24/24 | 93.7% | 32/32 | 82.5% | 6/8 |
| Strata Ultra | 24/24 | 93.8% | 32/32 | 80.6% | 7/8 |
| Strata UD-Q6_K_XL | 23/24 | 95.4% | 32/32 | 80.9% | 6/8 |

- 양자화 간 차이는 작다.
  - Q4 vs Q8: meta 89%, refs 98% 일치
  - Q4 vs UD-Q6: meta 94%, refs 99% 일치
- MTP 는 lossless speculative decoding 이라 출력이 거의 같다 (Q4 기준 refs 99.3%, meta 96.7%).
- 마지막 행의 refs 필드 일치율이 낮아 보이는 것은 앞 행에서 빈 배열이던 2건이 이번에 채워져 비교 대상이 늘어난 탓이다.

### meta 불일치 76필드를 원문과 대조 (32B vs Q4 + MTP + json_schema)

- **표기 차이 (정답 없음), 약 40필드**
  - language `"en"` vs `"English"` 16필드 (프롬프트가 형식을 지정하지 않음)
  - 전부 대문자인 제목·저자명을 Q4 는 일반 표기로 바꿈
  - 페이지 범위 `–` vs `-`
- **Q4 가 맞음**
  - DOI 의 `O`/`0` 오독 (32B 쪽 오류)
  - 두 단어 성(surname)의 뒷부분 누락 (32B)
  - 단체 저자 + 개인 저자를 한 문자열로 붙임 (32B)
  - 독일어 문서를 `en` 으로 표기 (32B)
- **Q4 가 틀림**
  - 약어로만 적힌 저널명을 엉뚱한 저널명으로 지어냄 (hallucination)
  - 일본어 문서의 저자 목록이 비어 있음
  - issue 에 이상한 값
  - 본문에 있는 DOI 누락
- **Q4 가 원문에 없는 것을 추론**: 저널명을 로고나 지식으로 채움. 사실관계는 맞지만 프롬프트의 "추론 금지" 위반.
- volume / issue 혼동은 양쪽 모두 몇 건씩.
- 정리: 표기 차이를 빼면 정확도는 비슷하다. Q4 는 필드를 적극적으로 채우는 경향이 있다.
  전환한다면 프롬프트에 language 형식(ISO 코드)과 "저널명 추론 금지"를 더 명확히 적을 것.

## JSON 강제

- 강제하지 않은 Q4 의 실패 5건은 모델 동작이다.
  - refs: 바깥 `[ ]` 누락 3건
  - meta: `<tool_call><function=…>` 환각 2건
  - 렌더링된 프롬프트를 Qwen4 reference 토크나이저 형식과 대조해서 템플릿 문제가 아님을 확인했다.
  - GPU Q4, GPU Q4 + MTP, CPU Q4 에서 모두 재현됐다.
- `response_format: {"type": "json_object"}` 는 llama.cpp 에서 **최상위가 객체인 JSON 만** 허용한다.
  - refs 는 첫 항목 하나만 내고 끝났다.
  - dedup 은 `{"groups": …}` 같은 객체로 바뀌었다.
  → 측정 3(Q8 + json_object)의 refs / dedup 결과는 무효.
- `json_schema` 에 `{"type": "array"}` 만 주면 refs 에서 빈 배열 `[]` 로 바로 끝나는 경우가 생겼다.
  - Q4 에서 2/24건, UD-Q6 에서 1건 (+1건은 깨진 출력)
  - 강제하지 않으면 같은 입력에서 7–12개 항목이 정상으로 나왔다.
- **refs 전체 스키마로 해결**: 다시 측정하니 빈 배열 0건, JSON 24/24, 속도 80.0 tok/s.
  - 최소 1개 항목
  - 항목마다 9개 필드 required + `additionalProperties: false`
  - authors 는 `{family, given}` 객체
  - year 는 정수 또는 null, type 은 enum
  - 정확한 항목 수를 강제하는 방안도 검토했지만 뺐다. OCR 텍스트를 빈 줄로 나눈 수가 실제 참고문헌 수와 맞지 않는다.
- 운영 적용 시: llmwrapper 나 클라이언트가 작업별로 **전체 json_schema** 를 보내야 한다. json_object 는 쓰지 않는다.

## Strata (Niko1221/Strata 0.2.28, Docker `ghcr.io/niko1221/strata:0.2.28-cuda13`)

- **Ultra(.strata)**: Strata 자체 엔진 `strata-q4-lite` 를 쓴다.
  - Turing(sm_75)에서 첫 요청에 `gdn_chunk kkt: invalid argument` 로 죽는다.
    GDN chunk 커널이 Turing 공유 메모리 한도(64KiB)를 512B 넘겨 요청하는 버그로, 아직 열려 있다 (upstream issues #8125, #8291, #8425).
  - `--chunk 64` 로는 안 되고, `STRATA_Q4_NO_CHUNK=1` 로 우회하면 돌지만 prefill ~70 tok/s, 생성 25–45 tok/s 로 쓸 수 없다.
- **UD-Q6_K_XL(GGUF)**: `strata --native` GGUF 빌드 엔진이라 이 버그가 없다.
  - 생성 113 tok/s, prefill ~1,200 tok/s.
  - refs 는 llama.cpp 보다 약 30% 빠르고, 나머지는 비슷하다.
  - 이 모델에서는 요청을 한 번에 하나만 처리한다.
- `response_format` 미지원: Qwen4 엔진은 샘플링 파라미터만 받고 400 을 돌려준다. thinking on/off 는 `chat_template_kwargs` 로 정상 동작.
- 첫 실행 때 GGUF 를 자체 형식으로 변환해 `/mnt/disk1/strata-data` 에 둔다 (36GB).
- 판단: JSON 강제가 없고 엔진이 아직 성숙하지 않아 보류. Turing 버그가 고쳐지면 다시 볼 만하다.

## 다음 단계 (결정 대기)

1. 운영 전환 방식
   - llm 서비스를 llama.cpp 로 교체: `--lazy-mode off`, MTP, `-np` 조정
   - 모델 파일을 NVMe 로 옮기거나 PLE 를 RAM 에 고정 (RAM 약 12GB 추가 사용)
2. llmwrapper / 클라이언트에 작업별 json_schema 추가
3. meta 프롬프트 보강: language 형식, 저널명 추론 금지
4. A6000 구매는 계속 보류: Qwen4 가 RTX 8000 에서 충분히 빠르다.

정리하지 않은 파일 (HDD `/mnt/disk1`):
- `llm_models/qwen4-35b-a3b/`: Q4_K_M, Q8_0, UD-Q6_K_XL, Strata Ultra + PLE Q8, 약 180GB
- `strata-data/`: 36GB
