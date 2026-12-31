# 084 — RTX 5070 Ti 워커 (Windows WSL2) 등록, worker 0.2.3 `PARALLEL`

2026-12-31

## 5070 Ti 워커 등록

연구실 PC 의 RTX 5070 Ti 16 GB 에 Windows WSL2 + Docker 로 워커(0.2.2, Q8_0)를 띄웠다. 그 PC 쪽 설치는 그 PC 의 Claude 세션이 했다.

운영 서버에서 확인: `/health` 200, 키 없는 `/v1/models` 401(gate 의 ALLOW 통과, 키 검사 작동), 키를 넣으면 200. `.env` 를 백업하고(`/mnt/disk1/backups/ocrserver/env.pre-rtx5070ti`) `OCR_REMOTE_BACKENDS` 에 `rtx5070ti`(slots 1)를 더했다. 키는 사용자가 운영 서버의 임시 파일(600)에 넣고, 스크립트가 읽어 `.env` 에 쓴 뒤 지웠다: 화면·로그에 나오지 않았다.

wrapper 재시작 03:20:17 → 13초 뒤 healthy (0.3.32), `[backends] rtx5070ti up`, `[resume] re-spawned 2`. 첫 3분:

| backend | 쪽 | 평균 | 범위 |
|---|---|---|---|
| rtx5070ti | 22 | 8.7 s | 1–19 s |
| paleoserver | 10 | 19.2 s | 9–47 s |
| local (chandra-a, 여러 쪽 동시) | 33 | 29.1 s | 2–97 s |

기록: `worker/RTX5070TI_WINDOWS.md` (Windows 에서 다른 점, 전력 제한, 그 PC 에서 아직 받지 못한 것).

## 한 쪽씩 → 여러 쪽 (worker 0.2.3)

16 GB 에 Q8_0 하나면 메모리가 많이 남는다. 슬롯을 늘릴 때 드는 메모리를 RTX 8000 GPU 0 의 남은 자리에서 쟀다(0.2.2 이미지의 llama-server 를 직접, F16, 문맥 18,000/슬롯, 전체 사용량 차이):

| `--parallel` | `--ctx-size` | 더 쓴 GPU 메모리 |
|---|---|---|
| 1 | 18000 | 9,796 MiB |
| 2 | 36000 | 10,414 MiB |
| 3 | 54000 | 11,032 MiB |

슬롯 하나에 약 618 MiB. `kv_unified=false` 라 `--ctx-size` 가 슬롯 수로 나뉜다(`n_ctx_slot = 18176`). 그래서 CTX × PARALLEL 을 준다.

0.2.3:

- `PARALLEL`(기본 1): `--parallel $PARALLEL --ctx-size $((CTX * PARALLEL))`. 1 이상 정수가 아니면 시작하지 않는다(64).
- 필요한 남은 메모리 = 12,288 (F16) / 7,168 (Q8_0) + 640 × (PARALLEL − 1). 자동 선택과 대기 판단 모두.
- compose `PARALLEL: ${PARALLEL:-1}`, 기본 태그 0.2.3.
- 0.2.2 에서도 `command: ["--ctx-size", "36000", "--parallel", "2"]` 로 같은 효과: llama-server 는 뒤에 준 값이 이긴다(`n_slots = 2` 확인).

로컬 빌드(`chandra-ocr-worker:0.2.3-test`)로 확인: `PARALLEL=x` → 거부, `PARALLEL=2` → `which` 가 F16, 서버 `n_slots = 2, n_ctx_slot = 18176`. 쪽당 속도는 재지 않았다(GPU 0 은 chandra-a 가 100% 쓰고 있어 의미가 없다). 5070 Ti 에서 2 슬롯으로 잰다.

wrapper 는 이미 원격 `slots` > 1 을 받는다(`b.inflight < b.slots`). 워커를 먼저 바꾸고 운영 서버 `.env` 의 slots 를 올린다.

## 남은 것

- 0.2.3 이미지 빌드·Hub push (`koprifossillab/chandra-ocr-worker:0.2.3`, latest). push 전 digest 확인.
- 5070 Ti: 전력 제한(Windows 관리자 `nvidia-smi -pl` + 부팅 시 작업), `POWER_MAX_W`, 2 슬롯 시험, 그 PC 의 설치 기록으로 문서의 ❓ 채우기.
