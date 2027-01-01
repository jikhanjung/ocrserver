# HANDOFF — 2027-01-01 (codex chatgpt.com 주소 막힘 · RTX 5070 Ti 워커 등록 · worker 0.2.3 PARALLEL · 원격 worker 0.2.2 GPU 접근 끊김 자가 복구 · PDF 업로드 상한 1 GiB · 업로드 PDF HDD 로 · 임베딩 서비스 Qwen3-Embedding-4B · wrapper 0.3.32·작업자 0.3.28 로그인 정지 자동 해제 · 리부팅 뒤 review 가 NVMe 에 쓰인 일 · 원격 worker 0.2.0 GPU 양보 · 원격 OCR worker 이미지 이관 · wrapper 0.3.31 원격 OCR backend · 0.3.30 잘린 쪽 다시 읽기·출력 한도 18,000 · 0.3.29 OCR temperature 0 · 0.3.28 잃어버린 항목 바로 재큐 · 0.3.27 검토 뒤집힌 상자 · 0.3.26 백필 /llm 쉼·학명 추출 재사용 · 0.3.25 검토 학명 사전 신호 · 0.3.24 OCR 검토 /tasks/review · /figures → /tasks · wrapper 0.3.23 /llm 1,800초 · LLM 2×128K·이미지 · 0.3.22 도구 요청 제외 · 0.3.21 참고문헌 스키마 상·하한 · LLM → llama.cpp Qwen4-35B-A3B)

> **🟢 01-01 codex 도판 작업 전부 실패 → hosts 고정 주소 변경 (devlog 085)**
> - **방금 한 작업**: 12-31 08:13 UTC 부터 codex 가 모두 `workspace routing discovery timed out`. 이 서버에서 chatgpt.com 의 두 IPv4 주소로 TCP 가 안 열림(이웃 Cloudflare 주소·api.openai.com 은 됨). `/etc/hosts` 의 chatgpt.com 고정을 사용자가 104.18.32.47 → 104.18.33.47 로 바꿈(01-01 11:40 UTC).
> - **현재 상태**: codex 정상, 도판 작업 성공 확인, 작업자 재시작 없음. PaperMeister 에 알림(실패 작업은 그쪽이 다시 냄).
> - **곧 해야 할 작업**: 같은 오류가 다시 나면 devlog 085 의 순서로 주소 확인. 막은 곳이 기관 방화벽인지 확인.

> **🟢 12-31 RTX 5070 Ti 워커 (Windows WSL2) 등록 · worker 0.2.3 `PARALLEL` (devlog 084)**
> - **방금 한 작업**: 연구실 PC 의 5070 Ti 워커를 `OCR_REMOTE_BACKENDS` 에 `rtx5070ti`(slots 1)로 등록, wrapper 03:20 UTC 재생성(0.3.32 그대로). 첫 3분 쪽당 8.7초. 슬롯당 메모리 약 620 MiB 를 재고 worker 0.2.3 에 `PARALLEL` 추가. 기록 `worker/RTX5070TI_WINDOWS.md`.
> - **현재 상태**: 이미지 `koprifossillab/chandra-ocr-worker:0.2.3` = `latest`, paleoserver 쪽이 a922646 에서 빌드·push (digest `c41d07f9…`, Hub 에서 확인). paleoserver 는 0.2.2·1 슬롯 그대로(8 GB 라 2 슬롯 안 들어감). 5070 Ti 는 아직 0.2.2·1 슬롯.
> - **곧 해야 할 작업**: 5070 Ti 를 `PARALLEL=2` 로 올린 뒤 운영 `.env` 의 slots 2, 한 시간 뒤 시간당 쪽 수 비교(늘면 3 시도). 그 PC 의 전력 제한(220 W, 부팅 시 작업)·`POWER_MAX_W`, 문서의 ❓(네트워크 방식·스크립트·배포판·Docker) 채우기.

> **🟢 12-31 원격 OCR worker 0.2.2 (devlog 083)**
> - **방금 한 작업**: paleoserver worker 가 양보 뒤 GPU 접근을 잃어(NVML Unknown Error, cgroup v2 + systemd) 8시간 못 올라온 일. `entrypoint.sh` 가 nvidia-smi 실패를 그대로 로그에 남기고, 60초(`NVSMI_FAIL_EXIT_S`) 계속 실패하면 끝나 restart policy 로 새로 뜬다. 선택 파일 `worker/docker-compose.devices.yml`(장치 직접 전달, 리눅스만).
> - **현재 상태**: 이미지 `koprifossillab/chandra-ocr-worker:0.2.2` = `latest`, paleoserver 쪽이 f34899a 에서 빌드·push (digest `d63bc509…`, Hub 에서 확인). paleoserver 는 12-31 10:13 KST 부터 0.2.2 + `docker-compose.devices.yml`(COMPOSE_FILE) 로 돈다. 이 서버는 12-31 00:58 UTC 리부팅으로 NVIDIA 595.112.13 적용, 모두 정상.
> - **곧 해야 할 작업**: 실제 양보 뒤 돌아오는 것과 실제 GPU 에서의 종료 70 자가 재시작은 아직 못 봤다.

> **🟢 12-30 PDF 업로드 상한 1 GiB (devlog 082)**
> - **방금 한 작업**: nginx `/ocr`·`/pdfs`·`/tasks` 본문 상한 500m → 1100m, `/ocr` 대기 30 → 120초. compose wrapper 에 `REVIEW_MAX_UPLOAD_MB=1100`. PaperMeister 0.33.7 이 1 GiB PDF 를 받게 된 데 맞춤.
> - **현재 상태**: nginx reload, wrapper 12-30 01:18 UTC 재생성(0.3.32 그대로). 실제 1 GiB 업로드는 아직 없음. paleoserver OCR worker 는 그쪽 리부팅 뒤 12-30 01:49 UTC 에 다시 붙었다.
> - **곧 해야 할 작업**: 처음 들어오는 큰 PDF(500 MB 이상)의 `/ocr` 답 시간과 wrapper 메모리 보기.

> **🟢 12-28 업로드 PDF 를 HDD 로 (devlog 081) · 12-25 임베딩 서비스 (devlog 080)**
> - **방금 한 작업**: (1) `data/pdfs`(103 GB) → `/mnt/disk1/ocrserver/data_pdfs`. wrapper·llmwrapper 는 그 폴더를 `/data/pdfs` 로 따로 bind(`create_host_path: false`), 워커 유닛 `PDF_DIR` 변경(사용자 sudo). 원본 삭제 끝, 루트 디스크 여유 35 → 138 GB. (2) compose `embed`(profile embed, GPU 1, vLLM pooling, Qwen3-Embedding-4B, 1024차원) + nginx `/embed/`. 긴 입력 처리 중 엔진이 죽고 멈춰서 입력 2048 토큰 상한·chunked prefill 끔. healthcheck 를 실제 임베딩으로, 사용자 crontab `*/2` 의 `embed-watchdog.sh` 가 unhealthy 면 재시작.
> - **현재 상태**: wrapper·llmwrapper 0.3.32 (llmwrapper 도 12-24 리부팅 뒤 교체됨, 리부팅·HDD 대기 확인 끝). embed 가 GPU 1 에서 PaperMeister 백필을 받는 중(클라이언트가 k=1.0 으로 늦춤, 완료 예상 12-29~30). 감시 로그 `/srv/ocrserver/data/embed-watchdog.log` 는 12-28 까지 비어 있음(재시작 0).
> - **곧 해야 할 작업**: 백필 동안 review 속도(llmwrapper `llm_requests`)와 감시 로그 보기. review 가 같은 클라이언트의 오래된 panels 작업 뒤에서 기다리는 일(devlog 080 §5)은 사용자가 그대로 두기로 함.

> **🟢 12-24 wrapper 0.3.32 · figures_worker 0.3.28 (devlog 079)**
> - **방금 한 작업**: (1) 12-23 리부팅 때 Docker 가 HDD 마운트보다 1초 먼저 떠서 wrapper 의 `/review`·`/backup` 이 NVMe 에 붙었다. 그 결과 review 383건이 `review input missing`. 입력 1,240개를 HDD 로 옮기고 wrapper 를 다시 만들었다. 사용자가 `docker.service.d/wait-disk1.conf`(`RequiresMountsFor=/mnt/disk1`)를 넣었다. (2) apt upgrade 로 작업자가 재시작된 뒤 `codex login status` 가 한 번 빈 출력으로 실패해 12시간 정지했다. 이제 로그인 확인은 3회 묻고, 로그인 정지는 5분마다 다시 확인해 스스로 푼다(`/internal/figures/worker/autoresume`). `/healthz` 에 `figures_worker_paused`.
> - **현재 상태**: wrapper 0.3.32 12-24 13:51 UTC 배포. 작업자 10개 0.3.28 13:57 UTC. llmwrapper 도 12-24 리부팅 뒤 0.3.32. Hub push 안 함(Hub 는 0.3.31 까지). 리부팅 끝.
> - **곧 해야 할 작업**: 리부팅 뒤 `docker exec ocrserver-wrapper-1 df /review` 가 `/dev/sda` 인지 확인(HDD 대기 설정이 처음 적용되는 부팅). 진짜 로그인 만료 때 자동 해제가 맞게 도는지는 아직 실제로 못 봤다.

> **🟢 12-21 원격 worker 0.2.0·0.2.1 GPU 양보 (devlog 078)**
> - **방금 한 작업**: `worker/entrypoint.sh` 가 모델 서버를 켜고 끈다 — `signal/yield` 파일, 다른 프로그램(메모리 +1 GiB), 전력 한도 초과면 내림, 5분 비면 다시 올림. 이 서버 GPU 0 에서 시험 통과, F16 첫 실행. F16·Q8_0·vLLM 품질 같음(34쪽).
> - **현재 상태**: 이미지 `koprifossillab/chandra-ocr-worker:0.2.0` = `latest`, paleoserver 쪽이 3459418 에서 빌드·push (12-21, digest `3ae178ce…`; 맨 위 레이어의 entrypoint·models.txt 가 소스와 같음을 확인). paleoserver 는 DiaRUGA 양보 단계를 붙인 뒤 띄운다.
> - **0.2.1**: 띄울 때 막혀 있었으면 `UP_AFTER_S` 를 기다린다(paleoserver 에서 SAM2 두 단계 사이 1초 틈에 올라오던 것). 소스 push, 빌드·push 는 paleoserver 쪽. paleoserver 는 15:57 KST 부터 0.2.0 으로 쪽을 읽는다.
> - **0.2.1 이미지**: paleoserver 쪽이 5e966cd 에서 빌드·push (digest `5e58f806…` = `latest`, 맨 위 레이어가 소스와 같음). 12-21 18:08 KST 부터 paleoserver 가 0.2.1 로 돈다. 시험 모델 `/mnt/disk1/chandra-worker-test/` (9.7 GB) 정리 여부.

> **🟢 12-18 원격 OCR worker 이미지를 이 저장소로 (devlog 077)**
> - **방금 한 작업**: PaperMeister `server/deploy/chandra-worker/` → `worker/`. 이미지 `koprifossillab/chandra-ocr-worker:0.1.0` 그대로(Hub 레이어로 소스 일치 확인). 등록 목록은 라이브 `.env` 에만.
> - **현재 상태**: paleoserver worker 는 12-17 06:44 KST GPU Xid 79 로 멈춤, 재부팅 전. wrapper 는 로컬만으로 정상.
> - **곧 해야 할 작업**: 처음 띄우는 기계에서 GPU 메모리로 모델 고르기·F16 확인(아직 실제 GPU 에서 안 돌았음).

> **🟢 12-16 wrapper 0.3.31 (devlog 076)**
> - **방금 한 작업**: 다른 서버의 GPU 도 OCR 에 쓴다 (`OCR_REMOTE_BACKENDS`, 주소·키는 라이브 `.env` 에만). 쪽마다 `backend`·`model` 저장.
> - **현재 상태**: wrapper 19:52, llmwrapper 19:53 UTC 배포. 로컬 6 + paleoserver 1 (RTX 3060 Ti, Q8_0, ~30초/쪽). 원격이 끊기면 그 쪽은 로컬이 다시 읽는다. Hub push 12-16 (0.3.31 만, digest `71cb7d20…`).
> - **곧 해야 할 작업**: `[backends] … lost` 로그와 backend 별 잘림 비율 보기.

> **🟢 12-16 wrapper 0.3.30 (devlog 075)**
> - **방금 한 작업**: 잘리거나 되풀이한 쪽을 0.3 → 1.0 으로 자동으로 다시 읽는다(스트리밍, 되풀이 3,000자면 중단). chandra `max-model-len` 18,000. `pages.truncated`·`temperature` 열과 API 필드.
> - **현재 상태**: chandra-a 16:39, wrapper·llmwrapper 16:40 UTC 배포. 잘림이 많던 두 문서: 17쪽 → 1쪽.
> - **곧 해야 할 작업**: 새 문서의 `[ocr] reread|truncated` 비율 보기. 잘린 쪽 재OCR 은 PaperMeister 새 PDF 뒤(사용자 결정).

> **🟢 12-16 wrapper 0.3.29 (devlog 074)**
> - **방금 한 작업**: OCR 요청에 `temperature: 0` 을 넣었다 (`OCR_TEMPERATURE`). 5월부터 보내지 않아 vLLM 기본값 1.0 으로 뽑고 있었다.
>   출력이 8,192 토큰에서 잘린 쪽은 `[ocr] truncated …` 로그를 남긴다 (상태는 그대로 `ok`). 배포: wrapper 10:22, llmwrapper 10:29 UTC.
> - **현재 상태**: 12-16 10:22 UTC 이전의 OCR 결과는 모두 temperature 1.0 이다. 목록: `/mnt/disk1/ocrserver/ocr_temperature_1.0/` (파일 13,784개, 약 44만 6천 쪽). 섞인 1건은 `force=true` 로 다시 읽었다. 0.3.28 의 재큐 로그는 이 배포 때 라이브로 확인했다 (panels 3건).
> - **곧 해야 할 작업**: 다시 읽기 순서(사용자 결정): PaperMeister 새 PDF → 잘린 쪽(같은 폴더 `cut_pages.tsv` 의 1.0 줄 1,314쪽 + `cut_pages_0.3.29.tsv`) → temperature 1.0 문서.
>   배포 뒤 잘린 쪽 5.4%(87/1,606). 같은 쪽 비교 끝(devlog 074): 되풀이 18쪽 중 0.2 는 8, 0.3 은 12, 1.0 은 17쪽을 끝까지 읽음. 대책은 0.3.30 에 들어갔다. 프롬프트(그림 설명이 본문에 붙는 것)는 시험하지 않았다.

> **🟢 12-16 wrapper 0.3.28 (devlog 073)**
> - **방금 한 작업**: 워커가 claim 할 때 그 워커 이름으로 남은 `processing` 항목을 바로 대기열로 돌린다 (`figures._requeue_lost`).
>   재부팅·docker 재시작·결과 전송 502 로 잃은 항목이 heartbeat 시간 초과(4,200초)를 기다리며 검토 screen 전체를 막던 것.
>   배포: wrapper 03:18, llmwrapper 03:19 UTC.
> - **현재 상태**: wrapper·llmwrapper 0.3.28, 워커 10개는 0.3.27 (워커 코드 변경 없음). 커널 7.0.0-48, NVIDIA 595.112.07.
> - **곧 해야 할 작업**: 라이브에서 재큐 로그(`[figures] requeued …`)가 실제로 나오는지 다음 재시작 때 확인.

> **🟢 12-16 wrapper·워커 0.3.27 (devlog 072)**
> - **방금 한 작업**: OCR 상자 좌표가 뒤집힌 블록(`534 779 236 800`)에 후보가 있으면 검토 문서 전체가 실패하던 것을 고쳤다 (`bbox: null`, 쪽 전체 이미지로 판정).
>   배포: 워커 10개·wrapper 01:43, llmwrapper 02:08 UTC.
> - **현재 상태**:
>   - 실패했던 3건(같은 문서) 중 첫 건 완료. 나머지 2건(`32ed8e36`, `1ba93994`)은 backfill 대기열.
>   - Claude 로그인이 만료되면 검토의 Opus 단계만 멈추고 자동으로 풀리지 않는다 (12-15 12:05 ~ 12-16 01:31 UTC 정지).
>     `claude auth login` 뒤 `POST /tasks/worker/resume`.
>   - `/llm` 슬롯 2개는 PaperMeister 참고문헌 추출과 검토가 나눠 쓴다. pm 쪽이 참고문헌을 동시 1건으로 줄인 뒤 검토 요청 7.5 → 2.0초.
> - **곧 해야 할 작업**: 위 2건 완료 확인.

> **🟢 12-15 wrapper·워커 0.3.26 (devlog 071)**: 백필 검토의 1차 거르기는 Qwen 요청마다 뒤에 `backfill_screen_pause_s`(1초)를 쉰다
> (`/tasks/worker/limit` 로 변경). 학명 추출 답은 `figure_ws/<file_hash>/review_taxa/` 에 쪽 텍스트 해시로 남겨 다시 쓴다.
> 05:2x UTC 배포: wrapper·llmwrapper·워커 10개 0.3.26.

> **🟢 12-15 wrapper·워커 0.3.25 — 검토 `taxon_dict` 신호 (devlog 070)**
> - **방금 한 작업**:
>   - `paleo` profile 에 후보 신호를 하나 더했다.
>     - 워커가 쪽마다 Qwen4 로 학명을 뽑고, SCODA 스냅샷에 없지만 닮은 이름이 있으면 후보로 삼는다.
>     - 판정은 문서당 한 번. 고치면 같은 단어의 다른 자리에도 넣는다 (`same_as`).
>   - `review_version` 은 `j1/f2/default@1+paleo@1/scoda-20261215`. 판정 캐시 키는 그대로라 기존 판정을 다시 쓴다.
>   - 배포: 04:5x UTC 에 wrapper·llmwrapper 재생성, 워커 10개 0.3.25 (사용자 sudo).
> - **현재 상태**:
>   - 스냅샷 `/srv/ocrserver/review_taxa/scoda-20261215.txt` (29,431개 이름, repo 밖).
>     다시 만들 때는 `scripts/review_taxa_snapshot.py`. 새 이름을 쓰면 `review_rules.PROFILES["paleo"]["taxa"]` 도 바꾼다.
>   - 파일럿: 후보 348개를 전부 Opus 로 → 고침 132.
>   - 17쪽 lichid 논문 시험: 고침 46 + 퍼뜨림 34, API 환산 $1.07.
> - **곧 해야 할 작업**:
>   - 사전에도 없고 닮은 이름도 없는 깨진 학명을 이미지에서 받아 적는 판정.
>   - 하루 상한 (P03 열린 것).

> **🟢 12-15 wrapper 0.3.24 — OCR 검토 (devlog 069, PaperMeister P03)**
> - **방금 한 작업**:
>   - `POST /tasks/review`·`GET /tasks/review/{job_id}` 를 추가했다 (`wrapper/review.py`, 규칙은 `wrapper/review_rules.py`).
>     - 처리: Qwen4 1차 거르기 → Opus `claude -p` 20건씩 → REREAD 5건씩.
>     - 판정 캐시 `review_verdicts`, profile `default`/`paleo`.
>     - 백필 간격 `backfill_interval_s`(60), Claude 만 멈추는 정지.
>   - `/figures…` 경로를 모두 `/tasks…` 로도 받는다 (옛 이름은 별칭). nginx 두 설정에 `location /tasks`.
>   - `llm_requests.client_id` 를 추가했다 (1차 거르기는 `ocrserver-review`).
>   - 12-15 03:04 UTC 에 wrapper·llmwrapper 를 재생성했다 (이미지 `ff41c43b…`). nginx 는 llm 설정 그대로 reload.
>   - 작업 파일: `/mnt/disk1/ocrserver/review` (`/srv/ocrserver/review` symlink).
> - **현재 상태**:
>   - 계약은 `docs/WRAPPER_API.md` "OCR 검토 API".
>   - PaperMeister 쪽(서버·데스크톱 연결)은 pm - paleoserver 세션이 구현한다.
>   - Opus 는 호스트 `claude` 로그인(사용자 개인 claude.ai 계정)을 쓴다.
> - **곧 해야 할 작업**:
>   - (12-15 03:07 UTC 완료) 워커 10개 0.3.24. 라이브 스모크(9쪽 paleo high): applied 2·kept 2, $0.056, 약 15초.
>     워커 갱신은 `sudo cp scripts/figures_worker.py wrapper/review_rules.py /srv/ocrserver/scripts/` + `sudo systemctl restart ocrserver-figures-worker@{1..10}.service` (`'@*'` 글롭은 이번에 재시작이 안 됐다).
>   - 하루 상한 (P03 열린 것).
>   - 실제 백필이 시작되면 Claude 사용량과 `/llm` 점유를 확인.

> **🟢 12-09 wrapper 0.3.23 (devlog 067)**: `/llm/` 시간 초과 600 → 1,800초 (nginx `proxy_read_timeout`, llmwrapper `LLM_UPSTREAM_TIMEOUT`). Hub push 12-09, digest `b5d27de3…`.

> **🟢 12-09 LLM 2 × 128K · 이미지 입력 · wrapper 0.3.22 (devlog 066)**: `.env LLM_CTX=262144 LLM_PARALLEL=2` → 요청당 131,072 토큰, 동시에 2건.
> `--mmproj` (NVMe `mmproj-Qwen4-35B-A3B-Q8_0.gguf`)로 이미지 입력이 된다. 0.3.22 는 `tools` 요청에 JSON 스키마를 붙이지 않고, 요청 기록의 base64 이미지는 길이만 남긴다.
> GPU 1 의 llm 33.8GB. Hub push 12-09, digest `b345ebe7…`.

> **🟢 12-09 wrapper 0.3.21 (devlog 065)**: 참고문헌 스키마의 `minItems` 1 이 참고문헌이 아닌 입력(표·도판 설명)을 빈 항목 반복 → max_tokens 잘림으로 만들었다 (47/4,178건).
> 이제 입력에 연도가 없으면 `[]` 를 허용하고, `maxItems = max(줄 수, 연도 수)` 를 건다. Hub push 12-09, digest `9f781556…`.
> 남은 실패는 클라이언트 `max_tokens` 가 긴 목록보다 작은 경우뿐이다.

> **🟢 12-09 wrapper 0.3.20 (devlog 064)**: llmwrapper 가 응답의 `model` 을 실제 모델명(`Qwen4-35B-A3B-Q4_K_M`, llama-server `/props` 에서 5분 캐시)으로 바꿔 준다.
> 스트리밍도 마찬가지이고, DB `llm_requests.model` 에도 이 이름이 남는다 (요청 본문의 `qwen` 은 `request_json` 에 그대로). 끄려면 `.env LLM_REPORT_MODEL=0`. Hub push 12-09, digest `6b0aca64…`.

> **🟢 12-08 LLM 전환 (devlog 062·063)**
> - **방금 한 작업**:
>   - `llm` 을 vLLM Qwen3-32B-AWQ → **llama.cpp Qwen4-35B-A3B Q4_K_M + MTP** 로 바꿨다 (02:45 UTC).
>     - 이미지는 digest 고정 `ghcr.io/ggml-org/llama.cpp@sha256:7f8c400f…`.
>     - 모델은 NVMe `/srv/ocrserver/models/qwen4-35b-a3b/`.
>     - `--lazy-mode off --load-mode none` 으로 PLE 를 RAM 에 상주시킨다.
>     - 4 슬롯 × 16k. 모델명은 `qwen` 그대로.
>   - **ocrwrapper 0.3.19** (wrapper·llmwrapper 02:56 UTC 재생성, Hub push 12-08, digest `9e5d2428…` = 운영 컨테이너 이미지).
>     - llmwrapper 가 refs / meta / dedup 프롬프트(thinking off)에 `response_format` json_schema 를 붙인다 (`wrapper/llm_schemas.py`, `.env LLM_JSON_SCHEMA=0` 이면 끔).
>     - `_meta.llm_model` 은 GGUF 이름으로 표시된다.
> - **현재 상태**:
>   - 모드 `llm+ocr`: chandra-a GPU 0, llm GPU 1 27.1GB + panels 섀도 3.3GB.
>   - 실제 경로로 76건 확인: meta 78 / refs 79 tok/s (이전 19 / 22), JSON 전부 정상.
>   - NVMe 루트 92% (남은 38GB).
>   - Qwen3 방식 `/no_think` 는 Qwen4 에서 먹히지 않는다 (`chat_template_kwargs` 는 정상).
> - **곧 해야 할 작업**:
>   - 며칠 동안 llm 요청 오류율과 JSON 깨짐 감시.
>   - NVMe 정리 (vLLM 이미지는 되돌리기용으로 당분간 둠, build cache 84GB).
>   - (12-08 완료) HDD 테스트 모델 정리: Q8 / UD-Q6 / Strata Ultra 와 `/mnt/disk1/strata-data` 삭제. `/mnt/disk1/llm_models/qwen4-35b-a3b/` 에는 운영 모델 백업(Q4_K_M + MTP, 35GB)만 남김.
>   - meta 프롬프트 보강은 클라이언트 쪽 일.

> **🟢 이 박스가 현재 상태의 전부다 (2026-10-20).**
> - **11-28 wrapper 0.3.18 (devlog 058)**: OCR 동시 처리 상한이 살아 있는 chandra 수 × 6 을 실행 중에 따른다(`OCR_CONCURRENCY`=12 는 상한만).
>   모드 스크립트는 더 이상 wrapper 를 다시 띄우지 않고 `POST /api/mode/done`(`X-Mode-Token`)을 부른다 → 모드 전환 중에도 OCR 이 안 끊긴다.
>   11-28 05:41 UTC 배포(로컬 빌드, **Hub push 아직 안 함**). compose 의 llmwrapper 도 0.3.18 로 적었지만 컨테이너는 0.3.17 그대로(role=llm 이라 변경 없음, 다시 띄울 때 `--no-deps`).
>   테스트 `wrapper/tests/concurrency_follow.py`. 배포 직후 모드 `2ocr`, 동시 처리 12.
> - **11-26 `LLM_GPU` (devlog 057)**: `.env LLM_GPU=0` 이면 llm 이 GPU 0 에 뜬다(기본 1). `mode-llm.sh` 는 그때 chandra-a 를 내리고 `--allow-no-ocr` 필수.
>   **라이브 `.env` 에 아직 `LLM_GPU=0` 이 남아 있다** — chandra-a 가 GPU 0 에 있는 동안 llm 을 띄우면 부딪힌다(11-27 chandra 45회 재시작). GPU 1 이 비면 1 로 되돌릴 것(사용자 결정 대기).
> - **11-24**: nginx 에 `/i2m/` 추가(devlog 056) — Image2Model 데모 컨테이너 `i2m-web`(image2model 저장소에서 띄움, CPU). 모드 파일 둘 다에 들어 있다.
> - **10-26 갱신**:
>   - **smo 학습은 끝났고 GPU 0 은 비어 있다**(10-26 10:17 UTC, nvo/smo 세션 통보). chandra-a 를 켤지는 사용자 결정을 기다린다(`./mode-llm.sh` → OCR + LLM, a 기동 경로는 미검증). 그동안 GPU 1 = LLM, OCR 정지.
>   - **panels 섀도(devlog 055)**: systemd --user `ocrserver-panels-shadow` 가 Astra panels 시도마다 figsplit ONNX(`B-f2l-1024L-v2` fp16, GPU 1, 약 3.3 GB)를 돌린다.
>     입력·Astra 답·ONNX 답을 `/mnt/disk1/ocrserver/panels_shadow/` 에 저장한다. 워커는 그대로다.
>   - codex 창은 0% 로 쉬는 동안 계속 밀린다. 지금은 11-02 06:11 UTC 까지다. 정시 리포트 cron 은 10-30 쯤 만료된다.
> - **GPU (10-23 05:02 UTC~) — LLM only, OCR 정지**: **GPU 1 = LLM** `honestjung/vllm-openai:0.20.2-p1` + Qwen3-32B-AWQ(29.9 GB, 모델은 HDD `hf_cache`).
>   사용자가 OCR 정지를 감수하고 `./mode-llm.sh --allow-no-ocr` 로 바꿨다(devlog 053 추가). chandra-a·chandra-b 는 정지 상태라 `/health` 502, OCR 요청은 실패한다.
>   **GPU 0 = scoremate-omr(smo) 학습**(10-23 06:1x UTC 시작, 약 2.5–3일, 37.6 GB). smo 세션이 **끝날 때까지 GPU 0 에 chandra 를 켜지 말라**고 요청했다 — 끝나면 알려 준다.
>   (그 전: figsplit `B-f2l-1280L-v2` 학습·평가가 끝났다, 19,500 step, best val 0.913.) 모드 스크립트는 GPU 0 이 바쁘면 chandra-a 를 띄우지 않는다.
>   **그동안 OCR 은 없다.** OCR 이 필요하면 GPU 1 을 OCR 로 되돌리는 수밖에 없다(`./mode-ocr.sh`, LLM 정지). smo 가 끝나면 `./mode-llm.sh` 로 OCR + LLM — a 기동 경로는 아직 미검증.
>   **모드 스크립트는 GPU 0 을 본다(devlog 053, `mode-lib.sh`)**: `mode-ocr.sh` 는 GPU 0 이 바쁘면 chandra-a 없이 OCR × 1 로 간다.
>   `mode-llm.sh` 는 OCR 이 0 이 되면 거절하고, `--allow-no-ocr` 일 때만 진행한다.
> - **이미지**: `ocrwrapper:0.3.17`(10-23 배포, Hub push, digest `95cc661e…`). PDF 렌더를 PyMuPDF(AGPL) → **pypdfium2** 로 바꿨다(devlog 050).
>   패키지는 `wrapper/requirements.lock` 으로 고정한다. 0.3.15 는 고정 없이 재빌드해 PyMuPDF 2.0 이 딸려 와서 0.3.16 으로 고정했다(Hub `4bf6ab40…`).
>   0.3.15 는 emSign CA 대응(certifi·pip·ca-certificates, devlog 049, Hub `afb5973f…`)이었다. nginx 도 10-23 새 `nginx:alpine` 으로 재생성했다.
>   **워커 `figures_worker.py` 0.3.12(pypdfium2)** 10-23 02:09 UTC 라이브 반영(사용자 sudo cp + restart), 10개 모두 0.3.12. 이전 `ocrwrapper:0.3.14`(10-20 08:03 배포, Hub push, digest `6f47af06…`), 워커 스크립트 `figures_worker.py` **0.3.11**(10-20 09:47 재시작, 실패 오류에 codex 의 turn.failed 메시지를 담음). 확인은 `curl -s localhost:8080/healthz`.
>   0.3.14: **ocrserver.db 를 WAL 로 전환**(시작 때 PRAGMA, 파일에 남음), `POST /internal/metrics`(수집기 → wrapper 가 metrics.db 에 기록),
>   **metrics.db 연도별 분리**(새해 첫 줄이 오면 전년도를 `metrics_YYYY.db` 로 보관하고 새로 시작, 조회 때 전년도를 ro ATTACH). 보관 정리는 하지 않는다(10년 ≈ 330 MB, 사용자 결정).
> - **도판 워커 10개**: systemd `ocrserver-figures-worker@1`…`@10` 모두 enabled·active. 동시 실행 수는 sudo 없이 런타임으로 조절한다.
>   `curl -X POST localhost:8080/figures/worker/limit -H 'Content-Type: application/json' -d '{"max_workers":N,"min_interval_s":S}'`
>   (0.3.11 상한, 0.3.12 간격, 0.3.13 상한 검사 원자화). **간격 S 는 워커마다 자기 항목 뒤에 쉬는 시간**이다.
>   10개가 살아 있으면 시간당 처리 ≈ 10×3600/(elapsed+S) 이다. 지금 쉬는 워커는 깨어난 뒤에야 새 S 를 따른다. S 상한 3600.
>   `.env` 기본값: `FIGURES_MIN_INTERVAL=10`, `FIGURES_HEARTBEAT_TIMEOUT=4200`. compose 기본값: `FIGURES_MAX_WORKERS=0`(무제한), `FIGURES_RESULT_TTL_DAYS=365`.
> - **큐 처리 순서** (`wrapper/figures.py` `_pick_queued`): 클라이언트 사이에서는 공평하게 돌고, 한 클라이언트 안에서는 **먼저 제출된 작업부터** 처리한다
>   (link 를 먼저 처리하지 않는다).
> - **codex 주간 한도 ≈ $1,300 상당 = 100%.** 비용은 link ≈ $0.3–0.5/항목(~150 s), panels ≈ $0.08–0.17/항목(~80 s).
>   **사용자 정책 (10-20 개정)**: 사용량 **75%까지 빠른 모드**(**max_workers 10**, S 10 — 10-20 08:15 5 → 10) → 75% 부터 느린 모드(max_workers 1).
>   느린 모드에서는 S 를 정해서 총 소진율 ≈ (100−used)/남은 시간 × 0.9 가 되게 맞춘다.
>   리셋이 감지되면(resets_at 변경 또는 used 급락) 빠른 모드로 돌아간다. 한도는 **예고 없이 일찍 리셋된다**: 10-17 20:40 과 10-20 06:32, 두 번 다 58%에서 리셋됐다.
>   현재 창은 **10-27 06:32 UTC 까지**(resets_at 1793082737)이고, 10-20 07:00 부터 빠른 모드다.
>   세션 cron(매시 정시 리포트, scratchpad `report.sh`)이 이 정책을 돌렸다. 세션 전용이라 세션이 닫히면 멈춘다.
>   10-20 22:27 부터 멈춰 있던 cron 을 **10-23 05:57 UTC 에 다시 걸었다**(세션 e8e40eac, job `170116e7`, 매시 :07, 7일 뒤 10-30 쯤 만료 — 한도 창 끝과 같다).
>   스크립트는 `/tmp/claude-1000/-home-jikhanjung-projects-ocrserver/e8e40eac-ef90-476c-8d5c-62c94cf477a4/scratchpad/report.sh`. 세션 전용이라 세션이 닫히면 멈춘다.
>   **10-23 05:40 확인: 한도가 또 일찍 리셋됐다** — used 0%, 새 창은 **10-30 00:00 UTC** 까지(resets_at 1793318432). 05:2x 부터 panels·link 가 들어와 빠른 모드로 처리 중이다.
> - **ocrserver.db 는 0.3.14 부터 WAL.** 이전(delete 저널)에는 긴 읽기가 wrapper 쓰기를 막았다(10-18 03:57 제 2분 쿼리 → 워커 500 18건). 큰 집계는 그래도 일일 백업에서 한다.
> - 일일 백업 잠금 5.9 s(10-19, busy timeout 5 s 초과)는 WAL 로 해소될 것이다 — 10-20 18:07 회차가 컨테이너 실행·WAL 첫 회.
> - **규칙 (사용자, 10-20): 호스트 프로세스는 컨테이너가 연 DB 파일(ocrserver.db·llmserver.db·metrics.db)을 ro 라도 열지 않는다.**
>   조회는 `docker exec -i ocrserver-wrapper-1 python3 -` 로 한다. 일일 백업은 `scripts/backup_db.sh` 가 **wrapper 컨테이너 안에서**
>   `backup_db.py` 를 돌린다(`docker exec`, compose 가 wrapper 에 `./backup_stage:/stage`·`/mnt/disk1/backups/ocrserver:/backup` 마운트, 10-20).
>   `/backup` 이 원본과 같은 장치면(디스크 미마운트로 컨테이너가 생성됨) 중단한다. 백업 스냅샷 파일은 라이브 DB 가 아니라 호스트에서 읽어도 된다.
>   10-20 08:10 수동 1회: 2.96 GB, 전체 9.5 s, integrity ok, 워커 오류 0(WAL).
> - 배포 규칙·호스트 상태는 아래 10-06 박스 그대로다(코어 4·5 격리, `--no-deps`, nginx `cp`).

> **(이전 박스, 2026-10-06)**
> 
> - **호스트**: 코어 4·5 격리(07-29) 이후 **MCE 패닉 0건** 유지. 09-08
>   03:51 UTC 정상 재부팅 이후 연속 가동.
> - **모드**: **OCR×1 + LLM** (`llm+ocr`), 09-14 09:30 UTC `mode-llm.sh` 로 전환.
>   **GPU 1 예산제 (devlog 045)**: `llm` 이 `LLM_GPU_UTIL=0.60` 만 선점(29.9GB,
>   KV 39k tokens), **~19GB 는 FigEx / dolfinserver2 학습 공용**. 값은
>   `/srv/ocrserver/.env` (`LLM_GPU_UTIL`, `LLM_MAX_MODEL_LEN=16384`). 긴 detect
>   학습날은 0.45 로 내려 `docker compose --profile llm up -d llm`. **기동 순서는
>   llm 먼저, 배치는 뒤** (vLLM free-memory 검사). `chandra-b` 정지, `.env`
>   `OCR_CONCURRENCY=6`. OCR 밀리면 `mode-ocr.sh` 로 OCR×2 (예외 경로).
>   **LLM 모드 실검증 완료**: `/llm/` resolver rewrite 경로 OK(1.7s), OCR 15/15,
>   GPU 1 에 15GB 외부 할당+연산 중에도 LLM 1.2s 응답.
> - **오늘 사고 (devlog 044)**: 00:54 UTC PaperMeister 가 ICC 프로파일 깨진
>   6쪽 PDF(`Hansen ... Hemisphaerocoryphe`, hash `694ab34…`) 제출 →
>   wrapper 세그폴트 → resume 이 같은 PDF 재렌더 → **크래시 루프 12분**
>   (재시작 11회, OCR 전면 502). 원인: PyMuPDF 는 스레드 세이프 아님, 워커
>   6개 동시 `fitz.open` 이 MuPDF 컬러스페이스 초기화에서 레이스.
> - **고침 (배포됨 01:06 UTC)**: `ocrwrapper:0.2.7` — 전역 `_mupdf_lock`
>   으로 렌더 직렬화 + `jobs.resume_count` / `OCR_RESUME_MAX_ATTEMPTS=3`
>   크래시 루프 가드. 같은 PDF 재제출 6/6 성공. Hub `0.2.7`+`latest` 푸시.
>   사고 잡 `7f775429` 는 `failed`. PaperMeister 가 01:26 UTC 에 같은 파일을
>   재제출(`e610f7e2`) → **6/6 done**. 사고 종결.
> - **디스크**: 루트 99%→**76% (82GB 여유)**. 백업 21개를
>   `/mnt/disk1/backups/papermeister/` 로 옮김(최신 3개는 `~/backups` 에 유지),
>   01:12 UTC 사용자가 hf_cache 의 Qwen3.5 27B/35B-A3B (52GB) 를
>   `/mnt/disk1/hf_cache_unused/` 로 이동 완료. 매일 04:00 KST 의
>   `~/backups/papermeister-*.db.gz` 는 **kopri_desktop(172.16.116.151) 이
>   ssh/scp 로 밀어넣는 것** (sshd 로그 19:04 UTC 확인) — 이 호스트엔
>   cron/timer/컨테이너 없음. `~/backups` 를 disk1 로 심링크하면 해결
>   (「곧 해야 할 작업」).
> - ⚠️ **배포 규칙** (유지): wrapper/llmwrapper 재생성은 `up -d --no-deps`.
>   `nginx.conf` 를 **에디터/`mv` 로 교체하지 말 것** (inode 고정). `cp` OK.
> - **도판 분할 (devlog 046·047)**: wrapper **0.3.5** (0.3.2 detect `hint_boxes[]` · 0.3.3 `release` · 0.3.4 **큐 페이지 `/figures`** · 0.3.5 `POST /figures/{kind}/{job}/cancel`) — `/pdfs`, `/figures/*`, `/api/figures`, `/internal/figures/*`.
>   호스트 워커 `scripts/figures_worker.py` 는 **systemd 유닛 `ocrserver-figures-worker` 로 09-17 00:06 UTC 부터 가동**
>   (User=jikhanjung, 인터프리터 `~/venv/ocrserver/bin/python3` — 시스템 python3 엔 fitz 없음). e2e(panels 70 s · detect 95 s) +
>   panels 파일럿 6/6 통과. 워커 상태는 `/status` 카드·`GET /api/figures`·`journalctl -u ocrserver-figures-worker -f`.
>   `.env`: `FIGURES_WORKER_TOKEN`, `FIGURES_MIN_INTERVAL=120`(09-18, 처음 300). nginx `/internal/` 은 loopback+172.18/16 만.
>   OCR 경로 무변 (회귀 15/15). 스모크 56 checks. e2e 산출물은 `/srv/ocrserver/figure_ws/510ea212…/`(3.6MB, 7일 TTL).
> - 이미지: `ocrwrapper:0.3.10`(10-06, `GET /healthz` — 버전·DB·INTEGRITY_FAIL; 0.3.9 = link 요약이 `segs` 항목 수를 셈; 0.3.8 = 워커 여러 개·claim 원자화, devlog 048), `ocrserver:0.1.1`, `nginx:alpine`(1.29.8).
>   **배포 확인은 `curl -s localhost:8080/healthz` 의 `version`·`status: ok`**. `wrapper/version.py` 를 이미지 태그와 함께 올릴 것(CLAUDE.md 배포 절차).
> - **ocrserver.db 백업**: 하루 1회 로컬 1개 + 무결성 검사(`scripts/backup_db.py`, jikhanjung crontab 18:07 UTC) → `/mnt/disk1/backups/ocrserver/ocrserver_YYYYMMDD.sqlite3`,
>   로그 `backup.log` 같은 폴더. 손상이면 `data/INTEGRITY_FAIL` → `/healthz` degraded. 오프사이트 없음(작업 큐·캐시라서, 사용자 결정).
> - **호스트**: 09-29 20:52 UTC 재부팅(커널 7.0.0-31 → **7.0.0-34**, libc6). 드라이버 595.91.07 DKMS 정상, 코어 4·5 격리·kdump 재적용 확인,
>   OCR 회귀 `kruskal1964.pdf` 15/15(82 s, 이전 두 회와 단어 유사도 기준선 안).
> - **도판 워커 2개**: systemd `ocrserver-figures-worker@1`·`@2`(id `jikhanserver-1/-2`, 스크립트 **0.3.9**, 09-30 04:46 반영). 옛 단일 유닛은 disabled.
>   로그 `journalctl -u 'ocrserver-figures-worker@*' -f`. 하나로 되돌리기 `sudo systemctl disable --now ocrserver-figures-worker@2`.
> - `.env` `FIGURES_MIN_INTERVAL=60` (09-21 11:01 UTC, 120 → 60, 사용자 결정).

> **(이전 박스, 2026-09-08 — nginx upstream resolve, devlog 043)**
> - chandra-b 정지 후 wrapper 재생성 → wrapper 가 chandra-b 의 옛 IP
>   `172.18.0.3` 을 받음 → nginx 정적 upstream 이 그 IP 로 OCR 요청 →
>   wrapper 404 → 05:40~07:53 페이지 3,765건 실패, job 13건 `done_with_errors`.
>   고침: `upstream chandra` 를 `zone` + `server ... resolve` 로 (09:40 배포).
>   chandra-b 부재 중엔 nginx 에러 로그에 30초마다 `could not be resolved`
>   노이즈 — 정상.

> **(이전 박스, 2026-07-30 — 참고용으로 남김)**
> 07-27 이후 이틀간 호스트가 **12번 더 죽었고**(MTBF 3.8h), kdump 12건 전수
> 디코드 결과 전부 동일한 **Fatal MCE — Bank 0(IFU), internal parity,
> PCC=1, ADDRV=0** 이며 **에러 CPU 가 10/12 건 CPU 5** — 결함이 **물리 코어
> 5 하나**에 몰려 있다. → **2026-07-29 06:58:33 UTC 부터 코어 4·5 오프라인**
> (`offline-bad-cores.service`, 16→12스레드). devlog 041.
>
> **✅ 17h 시점 결과 (07-30 00:05 확인): 두 증상이 동시에 멈췄다.**
> - 호스트 MCE 패닉 **0건** (기대 4.5건, 우연일 확률 1.1%).
>   uptime 20h = MCE 시대 최장 (이전 최장 10h47m).
> - LLM HTTP 500 **0건 / 1,441 요청** (기대 6.5건, 0.15%). 엔진 연속 가동
>   19h43m, `RestartCount` 안 늘어남. 마지막 500 은 격리 2.5h 전 04:22:50.
> - 부하는 동일 (요청 ~100/h, 생성 ~81k tok/h, GPU1 95~100%).
> → **040 의 "하나의 열화 CPU 가 프리즈와 세그폴트를 모두 낸다" 가 실험으로
> 확인됐고, 위치가 코어 5 로 특정됐다.** 039 의 AWQ/Marlin 가설 완전 종결.
>
> **⏳ 남은 판정: 24h = 2026-07-30 06:58 UTC (15:58 KST).**
> 이후 유일한 관찰 포인트는 **격리한 4/5/12/13 이 아닌 CPU 번호로 MCE 가
> 뜨는지** — 뜨면 다이 전체 열화 → **CPU 교체 즉시 착수**. CPU 4 에서 이미
> 2건 나왔으므로 교체 계획 자체는 유효하다. 지금 번 것은 **시간**이다.
>
> **BIOS 업데이트는 후순위** — 마이크로코드는 이미 OS 가 `0x2007006` 로드
> 중이고, 한 코어 편중은 전압 문제보다 실리콘 열화 그림. 중고 보드 벽돌
> 리스크를 먼저 질 이유가 없다. `--quantization awq` 는 **취소** — 하지 말 것.
>
> ⚠️ **서비스가 멀쩡해 보이는 것에 속지 말 것.** 복구가 2분이라 클라이언트
> 엔 짧은 502 로만 보인다. 판단은 `uptime` + `journalctl --list-boots`.
>
> ℹ️ `chandra-a` 는 **07-29 08:10 에 의도적 정지** (GPU 0 을 규조류 검출
> 작업에 사용 중). OCR 재개 시 `docker compose up -d chandra-a`.

이 파일은 작업 인수인계용. 작업 단위로 갱신.

## 방금 한 작업 (2026-10-08 ~ 10-20 — 워커 10개 · 상한/간격 API · 한도 페이싱 · figsplit)

- **figures_worker 0.3.10**(10-08, `2d48c1d`): 워커 여럿이 함께 시작할 때 서로 지운 폴더 때문에 나던 FileNotFoundError 를 고쳤다.
  sweep_workspaces 가 동시에 돌아도 되게 했다. 워커를 `@1`…`@10` 으로 늘렸다.
- **wrapper 0.3.11–0.3.13**(10-16, `86b19b0`·`5af3c35`): `POST /figures/worker/limit` 을 추가했다. `max_workers` 로 동시 실행 상한을,
  `min_interval_s` 로 간격을 런타임에 바꾼다. claim 할 때 상한을 원자적으로 검사한다. 이제 워커 수를 바꾸는 데 sudo 가 필요 없다.
- **결과 TTL 365일**(10-16, `d63f154`): 도판 결과 보관 기간을 1년으로 늘렸다. figsplit 이 panels 답과 PDF 를 학습 말뭉치로 쓴다.
- **codex 한도 페이싱 운영**(10-16 ~ 10-20, 세션 cron): 처음 정책은 50%까지 빠른 모드, 이후 느린 모드였다.
  - 느린 모드에서 총 소진율을 0.32–0.34%/h 로 유지했다.
  - link 는 S=3600 에서도 시간당 ~10건 ≈ $4/h 라, 이 방법으로는 더 낮출 수 없다.
  - panels 는 S 700–1400 이면 $3/h 안팎이다.
  - 그런데 리셋이 두 번 다 58%에서 일찍 와서 아껴 둔 한도를 잃었다 → 10-20 사용자가 전환 기준을 **75%** 로 올렸다.
- **wrapper 0.3.14**(10-20 08:03, `3f9759c`): ocrserver.db WAL 전환, `POST /internal/metrics` + metrics.db 연도별 분리.
  수집기(`metrics_collector.py`)는 HTTP POST 로 바꾸고 유닛은 `User=jikhanjung`(사용자 sudo cp + daemon-reload, 08:07:50 첫 POST 확인).
- **호스트에서 라이브 DB 를 열지 않게**(사용자 규칙 10-20): report.sh 는 `docker exec`, 백업은 wrapper 안에서 실행(`6d0d46c`, compose 에
  `/stage`·`/backup` 마운트, 08:10 수동 1회 2.96 GB 9.5 s ok), figsplit 은 백업 스냅샷만 읽음(figsplit `9b60a6d`).
- **동시 상한 5 → 10**(10-20 08:15, 사용자): 첫 한 시간 $59(약 4.5%/h, link 많을 때).
- **figures_worker 0.3.11**(10-20 09:47, `df357a4`): `codex exit 1:` 뒤가 비던 실패의 원인은 OpenAI 쪽
  "Selected model is at capacity" 였다(07:45·09:27 에 몇 초 간격으로 2건씩). 이제 그 메시지가 오류에 보인다. 재시도되어 영구 실패는 늘지 않음.
- **DB 잠금 사고**(10-18 03:57–03:59): 제가 라이브 DB 에 돌린 2분짜리 집계 쿼리 때문에 워커 500 이 18건 났다.
  스스로 회복했고, 고아 claim 2건은 05:08 stale requeue 로 다시 큐에 들어갔다. 교훈은 위 박스에 적었다.
- **figsplit 지원**: 사용자 요청으로 말뭉치 v2 질의에 답했다.
  - panels 완료 누적 34,937 (prompt `panels-v1-e3892d3aaa02`). PDF 9,699편 중 panels 있음 5,757, link 만 있음 1,288, link 없음 2,736.
  - 말뭉치는 10-18 18:07 백업을 쓰도록 권했다. ocrserver DB 쓰기는 figsplit 에서 하지 않는다.
- **smo**(scoremate-omr): A-v3 학습 결과를 전달받았다(90k 배포, 실스캔 0.942). ocrserver 와는 무관하다(OMR 은 여기서 돌지 않음).
- `~/.local/bin/claude-restart-all` 설치(10-20, "반장" 세션 요청 + 사용자 승인): tmux 의 idle claude 를 업데이트하고 재시작하는 스크립트다.

## 이전 작업 (2026-09-30 ~ 10-06 — GitHub 정리 · /healthz 배포 · DB 백업)

- **gh 설치·로그인**(사용자, 09-30): `jikhanjung`, 프로토콜 ssh, 토큰 `~/.config/gh/hosts.yml`(평문, 600). billing·packages 조회 권한은 없음
  (`gh auth refresh -s user` / `-s read:packages`).
- **GitHub Actions 저장공간 정리**(09-30, 메일 "포함 저장공간 0.5 GB 소진"): 비공개 저장소 artifact 만 과금 — 원인은 TouchlineAnalyst
  설치 파일 8.2 GB. TouchlineAnalyst 29개 삭제(1개 남김, 0.27 GB) + 보관 90 → 7일, Modan2(공개, 과금 무관) 836개 삭제 + 보관 → 14일.
  Release 첨부는 별개 저장이라 무영향. TouchlineAnalyst 는 Release 가 없어 남은 artifact 1개가 유일한 배포본.
- **10-01 00:28 docker 재시작**: 사용자의 `sudo apt update`(+업그레이드, docker 29.8.2) — 자동 업그레이드 아님. 컨테이너 자동 복구.
- **link 구간 형식(P03) 운영 실측**: 09-30 03:44 배치 146/146 done, 실패·stall 0. 같은 논문 65편 예전 형식 대비 시간 69%·출력 56%,
  시간 = 출력 모델(104 s + 34 s/1k)과 일치. 옛 형식에서 두 번 실패한 `79fa0b44` 16항목 전부 1회 완료. `d=` 14.5% 는 동상 표기 많은 두 논문에
  몰린 정당한 사용(`b1a0017f` "same", `68553a9d` "»"). 항목을 잘게 나누면 고정비로 이득이 사라짐(`83355e51` 4 → 9항목, 시간 105%).
- **wrapper 0.3.10**(10-06, 다른 세션의 `8b19499`·`fec01ba` pull 후 배포): `/healthz` + nginx 두 설정에 `location = /healthz`(정확 매칭,
  `/health` 는 vLLM 그대로). version.py 0.3.10, 스모크 80, nginx -t(compose 네트워크) 통과, `mode-llm.sh` 재실행 — chandra·llm 무재시작.
- **ocrserver.db 백업**(10-06, "반장" 세션 요청 → 사용자 결정으로 축소): 매시·오프사이트 대신 일일 로컬 1개 + 무결성 검사. 원본이 DELETE 저널이라
  백업 중 wrapper 쓰기가 막힘(busy timeout 5 s) → NVMe 로 한 번에 복사해 잠금 3.4 s. 첫 스냅샷 10-06 07:44(2.13 GB, ok), 손상 시나리오 검증.
  커밋 `631a5c6`, 라이브 스크립트 sudo cp 완료.

## 이전 작업 (2026-09-29 밤 ~ 09-30 — 재부팅 · link 출력 분석과 구간 형식 A/B · 한도 오탐)

- **재부팅** (09-29 20:52 UTC, 사용자): 커널 7.0.0-34. 드라이버·코어 격리·kdump·컨테이너·워커 2개 자동 복구, OCR 회귀 15/15.
  워커 2개로 panels 시간당 ~60–76건(1개 때 ~25).
- **link 출력 분석** (`docs/FIGURE_LINK_STALLS.md` §5–6): 출력의 88.6% 가 최종 JSON, 소요 ≈ 94 s + 33.5 s/1k 출력 토큰(r = 0.96).
  항목 설명 구절의 89% 가 캡션 중복. panels 는 고정비 지배라 출력 간소화 효과 작음.
- **구간 형식 A/B** (캡션을 조각으로 한 번만, 스크립트가 원래 스키마로 복원): 같은 link 10건 × v1–v3 = 30회, stall 0·스키마 오류 0,
  출력 55–65%·시간 65–75%, v3 설명 유사도 0.88. 스크립트 `scripts/experiments/link_segments/`(결과 `~/.cache/ocrserver-ab/`).
  A/B 도중 제가 운영 워커 `@2` 의 codex 세션 하나를 A/B 것으로 착각해 끊음(panels 4993, 시도 1회 소모 후 재처리) — README 에 주의 기록.
- **P03 제안서** `devlog/20260930_P03_link_segment_format_proposal.md` → **PaperMeister 가 바로 도입**: 09-30 03:44 에 `segs` 형식 link 144건 제출
  (`link-v1-8d37240149cd`).
- **한도 오탐 (09-30 03:59 → 04:46)**: 정상 완료된 link 답의 notes "OCR **quota**tion-mark rendering" 이 워커 fatal 문자열 `quota` 에 걸려 답을
  버리고 두 워커 일시정지(~47분). 0.3.7 에서 정지가 제대로 유지되게 고친 뒤 처음 드러난 오판. **워커 0.3.9**: 완료된 턴은 fatal 아님,
  미완료 턴도 codex 오류 이벤트·stderr 에서만 찾음(`dab19d0`). 사용자 반영 후 resume.
- **wrapper 0.3.9**: `/figures` link 요약이 `segs` 의 `e` 줄 라벨로 항목 수를 셈(`89a89d3`). 구간 형식 답의 실제 완료 건으로는 아직 미확인.

## 이전 작업 (2026-09-29 — 도판 워커 2개, devlog 048)

- 09-25~29 누적: panels done 473 → 2,697, link 291 → 572. 24 h 호출 529/529 ok(09-29). link failed 누적 10 — 새 5건 중
  `79fa0b44`·`e0837de8` 은 **같은 크기로 재제출돼 또 실패**(클라이언트가 더 잘게 나눠야 함). panels budget_exhausted 5(09-25 22:48–23:32
  연속, 600 s 초과 — 그 시간대만), panels cancelled 100(09-25 03:58 클라이언트 취소).
- **워커 2개로** (사용자 결정): wrapper 0.3.7 — 워커 프로세스별 상태 행·집계, **fatal 일시정지가 워커의 상태 보고로 바로 풀리던
  기존 버그 수정**, 워커 flock·프로세스별 간격 파일, systemd 템플릿. 전환 직후 두 워커가 같은 항목을 claim(경합) →
  **0.3.8** 에서 조건부 UPDATE 로 원자화, 스모크 79 checks(병렬 claim 검사 추가, 옛 코드로는 실패 확인). 이후 두 워커가 서로 다른 항목 처리 확인.
- `figure_ws` 7.9 GB(09-29, 7일 넘은 폴더 0 — TTL 동작), 루트 82%.

## 이전 작업 (2026-09-21 ~ 23 — 대형 배치 · 0.3.6 · Astra/Opus 5.5 비교)

- Barrande 미완 4장(Pl. 1·I·2B·3) 을 클라이언트가 1장씩 재제출(`4e377fbc`) → 4/4 done(214–318 s). 3묶음 `e7708b8a` 1/3 은 형식상 done 이지만
  9도판 중 1개만 답한 잘린 답(재연결 2회 뒤)이었다.
- panels 배치 254항목(09-21 10:37 제출, 24편) **254/254 done**, 12.5 h, 실패 0, 패널 4,857. 도중 `FIGURES_MIN_INTERVAL` 120 → **60**.
- **wrapper 0.3.6**: `/figures` 큐 페이지가 0.3.4 부터 "확인 중..." 에서 멈춰 있던 원인 = 정규식 `\\/` 문법 오류로 스크립트 전체 미실행.
  수정 + `alive` 기준 `max(180, MIN_INTERVAL+60)`. Hub `0.3.6`+`latest`, 커밋 `b3f2d61`.
- link 대형 배치(09-23 00:39, **165항목 / 99편**, 새 link 프롬프트·reading set) 진행 중 — 05:26 기준 done 18, 실측 ~18분/항목 → ~44 h.
  stall 1건은 재시도에서 done.
- **Astra vs Opus 5.5 비교** (`claude -p`, 구독 로그인): 작은 항목 6건은 2.3–4.5× 빠르고 판정 동일, 큰 link(116쪽 도판 10·항목 360)는
  623 s vs Astra 1,296 s(+ stall 2,074 s), 구조 동일하나 Opus 는 묶음 주석·배율을 줄여 씀. 9월 8일 10장 panels 에서 Opus 5.5 IoU 0.976
  (기준 4장 한정)이지만 **15866(27패널)에서 26·27번 표본을 자름 — 얽힌 도판은 Astra 가 낫다**. Artifact: 비교 `5NYKaa6wyY7bfoqWxjL2vN`,
  아카이브 `DFCrmzKYwG9ayDUC5rmjyA`(v4, 링크 공개).
- **link 소요 시간 = 답 길이** (112건: 출력 토큰 r=0.87, 항목 수 0.81, 쪽수 0.33). ≈ 150 s + 33 s/1k 출력 토큰.

## 이전 작업 (2026-09-17 아침 — 첫 실사용 7시간, 워커 버그 둘 수정)

- PaperMeister H 가 link 30편을 넣음. 첫 편 46쪽 968 s → link 상한 3600 s·heartbeat 4200 s 로 (sleeping 창에서 무손실 적용).
- 6시간 뒤 점검에서 버그 둘: `Reconnecting…` error 이벤트를 실패로 오판해 **유효한 답 두 개(각 47분) 폐기** → 1차 답을 내부 API 로
  살림 · 웹소켓 stall 이 3600 s 상한을 통째로 소모 → stdout 스트리밍 + 900 s idle 감시. 가짜 codex 4 경로 검증, 사용자가 설치.
- 클라이언트 쪽 관찰: 같은 논문이 같은 초에 link 잡 3개 (e5def301…), 긴 논문의 skipped 다수. devlog 047 에 기록.

## 이전 작업 (2026-09-17 새벽 — 워커 systemd 가동, 파일럿·계약 테스트)

- 사용자가 유닛 설치 → 시스템 python3 에 fitz 없어 크래시 루프 → 유닛 `ExecStart` 를 `~/venv/ocrserver/bin/python3` 로 (`0d4c6d1`) → 재설치, 가동 확인.
- wrapper 0.3.2(detect 쪽 단위 `hint_boxes[]`) · 0.3.3(SIGTERM 시 `release` 즉시 재큐, 실측 4 s). Hub `0.3.3`+`latest`.
- PaperMeister G 수령: `docs/figure_server_spec_v2.md` + 프롬프트 3벌 → `wrapper/tests/contract_spec_v2.py` 27 checks, 서버 변경 없음.
- panels 파일럿 6장(라이브 코퍼스, fsis 프롬프트) 6/6, 70–88 s/장. 크롭 시트는 Artifact 로 사용자에게.

## 이전 작업 (2026-09-16 밤 — 호스트 워커 + wrapper 0.3.1, devlog 047)

- `scripts/figures_worker.py` + `scripts/systemd/ocrserver-figures-worker.service`. claim → 작업 폴더/렌더 → `codex exec` →
  result. 치명/예산/실패 판정, heartbeat, 5분 간격, 폴더 TTL. 자세히 devlog 047 표.
- e2e: 라이브 wrapper 에 workspace 업로드 + panels(fsis 프롬프트 그대로) + detect(임시 프롬프트) → 둘 다 done.
  잡은 버그 둘: 서버 `pdf_path` 가 컨테이너 경로(→ 0.3.1 에서 제거, 워커는 자기 PDF_DIR) · `page_text` 가 img-alt 만 있는 Figure 블록을 버림.
- **설치 대기**: `/srv/ocrserver/scripts` 가 root 소유라 워커 복사·유닛 등록 모두 sudo (devlog 047 §설치).

## 이전 작업 (2026-09-16 저녁 — wrapper 0.3.0 도판 잡 API 뼈대, devlog 046)

- `wrapper/figures.py` 신규(라우터) + `main.py` 3줄. 계약은 devlog 046 표. 프롬프트는 요청에 실려 오고 서버는 구조만 검증.
- 워커 전용 내부 API(claim/heartbeat/result/worker-status/workspace) — 토큰 + nginx allow-list.
- 스모크 `wrapper/tests/smoke_figures.py` 56 checks. 배포·검증 완료. Codex 가 작업 폴더 PNG 를 스스로 여는 것도 실측 확인(P02 §3.3).
- 다음: **2단계 호스트 워커** `scripts/figures_worker.py` (devlog 046 §다음).

## 이전 작업 (2026-09-16 — 도판 분할 서비스 설계, P02 · 코드 변경 없음)

- **P02** `devlog/20260916_P02_figure_split_service_design.md` — PaperMeister P16 §6 을 서버 명세의 원본으로 두고
  ocrserver 쪽 구현을 정리. 짝 문서 PaperMeister `docs/figure_pipeline_client_plan.md` (커밋 e066205).
- 사용자 결정 8건 기록(P02 §0): ①조립은 클라이언트 · ②③ 전부 Astra(codex, Opus 없음) · 의심 도판은 `/figures/detect`
  로 재판정하되 **Astra 가 논문 작업 폴더에서 앞뒤 쪽·전체 텍스트를 스스로 본다** · 프롬프트는 요청에 실려 옴 ·
  `panel_key` 에 entries 없음 · 호출 5분에 1건(`FIGURES_MIN_INTERVAL=300`).
- 구조: wrapper(컨테이너, DB writer) + **호스트 워커**(systemd, codex 실행, 내부 API 로 claim/result).
- 서버 착수 조건: PaperMeister 쪽 준비 A~G(P17 §4) 가 끝나 명세 v2 + 프롬프트 3벌이 넘어올 때. **그 전엔 서버 작업 없음.**
- 라이브 상태 변화 없음 (`llm+ocr` 유지).

## 이전 작업 (2026-09-14 — GPU 1 예산제 + LLM 모드 전환, devlog 045)

- 결정: GPU 0 = OCR 전용, **GPU 1 = llm(상주, 0.60) + 배치 작업 공용**.
  MIG 불가(Turing), 컨테이너 스왑·MPS 는 안 함.
- `docker-compose.yml` llm: `${LLM_GPU_UTIL:-0.60}`, `${LLM_MAX_MODEL_LEN:-16384}`.
  `.env` 에 두 값 추가. `mode-llm.sh` 가 `.env` 읽어 값 표시 + llmwrapper 도 기동.
- `./mode-llm.sh` (sudo 불필요했음 — 파일·docker 전부 jikhanjung 권한) → 검증 4종
  통과 (devlog 045 §검증). 실측: 가중치 18.1GiB + KV 9.6GiB = 29.9GB, 여유 ~19GB.
- 같은 날 앞서: fsis2026 의 Astra 도판→패널 분할 도구를 `scripts/subfigure/`,
  `docs/subfigure/`, `docs/SUBFIGURE_SPLIT.md` 로 가져옴 (커밋 f10aacd).

## 이전 작업 (2026-09-09 — wrapper 0.2.7, devlog 044)

**후속 (01:10~01:40 UTC, 코드 변경 없음):**
- 사용자: Qwen3.5 27B/35B-A3B 를 `/mnt/disk1/hf_cache_unused/` 로 이동 → 루트 76%.
- PaperMeister 가 Hansen PDF 재제출 (`e610f7e2`) → 6/6 done. 사고 044 종결.
- `~/backups` 일일 백업 출처 규명: kopri_desktop(172.16.116.151) 이 19:04 UTC
  에 ssh 키 `jikhanjung@kopri_desktop` 으로 접속해 scp. 이 호스트엔 cron/timer
  /컨테이너 어디에도 없음. 심링크 처리는 사용자 몫 (「곧 해야 할 작업」).
- `chandra-b` 기동 → OCR×2 복귀. 상단 박스 참고.

1. **상태 점검**: wrapper `Restarting (139)` RestartCount 11, 커널
   `uvicorn: segfault at 0 ip 0` × 11 (CPU 0~15 분산, 코어 5 무관).
   DB 의 유일한 `processing` 잡 = 00:54 제출된 6쪽 PDF, 매 재시작마다
   `[resume] re-spawned 1` 직후 `cmsOpenProfileFromMem failed` → 죽음.
2. **재현**: 원샷 `ocrwrapper:0.2.6` 컨테이너에서 순차 렌더 6/6 OK, 6스레드
   동시 렌더 3회 중 2회 exit 139 (나머지 1회도 `FzErrorFormat` 1쪽).
3. **응급**: 사용자가 원샷 컨테이너 SQL 로 잡 `7f775429` → `failed`. 루프 종료.
4. **0.2.7**: `wrapper/main.py` — `_mupdf_lock`(`threading.Lock`) 으로
   `_pdf_page_count`·`_render_one_page` 직렬화; `jobs.resume_count` 컬럼
   (ALTER 자동), `_resume_processing_jobs` 가 `OCR_RESUME_MAX_ATTEMPTS`(3)
   초과 시 `failed` 처리. 새 이미지 6스레드×5회 전부 OK.
5. **배포**: compose 두 곳 0.2.7 → `/srv/ocrserver/` 복사 →
   `up -d --no-deps wrapper llmwrapper`. `/api/services` 200, `_meta.images`
   0.2.7. 같은 PDF 를 `client_id=claude-verify-044` 로 재제출 → 6/6 ok.
   Hub `0.2.7` + `latest` 푸시 (digest `6068e4fb…`).
6. **디스크**: `docker builder prune -af`(4.7GB) + dangling + 0.2.1~0.2.5
   태그 제거, `~/backups` 21개 → `/mnt/disk1/backups/papermeister/`.
   99% → 91%.
7. `docs/WRAPPER_API.md` 환경변수 표에 `OCR_RESUME_MAX_ATTEMPTS`.

## 이전 작업 (2026-09-08 — nginx upstream resolve, devlog 043)

1. **원인 조사**: `done_with_errors` 13건 전부 `404 Not Found for
   http://nginx/v1/chat/completions`. wrapper 로그에 nginx 발
   `POST /v1/chat/completions 404` → nginx 가 wrapper 에게 OCR 요청을
   보내고 있었음. `docker inspect`: wrapper IP = chandra-b 의 옛 IP.
2. **응급 조치 07:53**: chandra-a 만 있는 conf 로 nginx
   `--no-deps --force-recreate` (reload 는 chandra-b 이름 해석 실패 +
   inode 불일치로 불가). 이후 404 0건.
3. **근본 조치 09:40**: `resolve` 검증(throwaway nginx + alias 컨테이너로
   등장/소멸 테스트) 후 dev 트리 conf 수정 → `/srv/ocrserver/` 복사 →
   reload. chandra-b 없는 상태에서 정상.
4. 메모리 `feedback_stop_chandra_b_minimal` 정정 (IP 재사용 시 위험).

## 이전 작업 (2026-08-28 — wrapper 0.2.4 공평 분배 스케줄러, devlog 042)

1. **문서 정비** (`9d1ce1e`, `8861592`, `a18f219`): 다른 컴퓨터에서 호출하는
   법(`docs/ENDPOINTS.md` 「다른 컴퓨터에서 접속하기」, 서버
   `172.16.112.150:8080`), 0.2.1~0.2.3 누락 API(`force`, `total_pages`,
   `in_progress`, `_meta.images/llm_model`, 파일명 fallback dedup, 모드 전환
   503), 업로드 상한 200MB→**500MB**(실제는 nginx `client_max_body_size`),
   LLM 모델명 Qwen3-14B→32B-AWQ 정정, `_meta.mode` 값 목록(`1ocr`/`2ocr`/...).
2. **OCR×2 전환 확인**: 사용자가 `mode-ocr.sh` 실행, chandra-b `init engine
   344s`, 03:57 UTC 완료. nginx `least_conn` + 두 백엔드.
3. **wrapper 0.2.4** — `wrapper/main.py`에 `_FairScheduler`
   (`asyncio.Condition`, 클라이언트당 상한 `ceil(CONCURRENCY/활성 수)`),
   `/api/services.scheduler`, `/api/stats.active_clients`,
   `recommended_concurrency` = 호출자 몫(`?client_id=`/`X-Client-ID` 지원).
   `/status`·`/` 라벨을 "클라이언트 N개 · 클라이언트당 M"으로.
   시뮬레이션 + 실배포 검증: 6분간 0/1이던 1쪽짜리 job 12개가 배포 1분 내 완료.
4. **배포 사고**: `up -d wrapper llmwrapper`(--no-deps 없이) → `llm` 기동
   (15초 내 stop, GPU 충돌 없음) → wrapper IP 변경 → nginx 502 ~2분 →
   `nginx -s reload`로 복구. 두 번째 배포는 `--no-deps`+reload로 무사고.
5. 메모리 저장: `project_wrapper_recreate_no_deps_nginx_reload.md`.
6. **0.2.5**: `recommended_concurrency_new_client` + `client_id` 응답 필드
   (id 없이 불러도 안전한 값을 고를 수 있게). `--no-deps`+reload 배포, 무사고.
7. **0.2.6**: 대시보드(`/`) job 테이블에 「클라이언트」 열 (`client_id`).
   `ocrwrapper:0.2.6` + `latest` Hub 푸시.
8. PaperMeister 쪽에 `?client_id=` 로 `recommended_concurrency` 읽는 안내 **완료**
   (사용자가 직접).
9. **nginx resolver 전환** (`nginx.ocr.conf`/`nginx.llm.conf`): `upstream wrapper`
   블록 제거, `resolver 127.0.0.11 valid=10s` + `set $wrapper/$llm/$llmwrapper`
   + 변수 `proxy_pass`, `/llm/` 접두어는 `rewrite`로 제거. 컨테이너 안
   `nginx -t -c`로 두 파일 검증(LLM 설정은 llm 컨테이너 꺼진 채로도 통과 —
   static upstream 때는 불가능했음) → 라이브 reload → 전 경로 200 → wrapper를
   일부러 다른 IP(.2→.7)로 재생성해도 reload 없이 200, unreachable 0건.
   `chandra` upstream은 `least_conn` 때문에 static 유지 (mode 스크립트가 reload).
10. 08-28 03:14 재부팅 사유: 사용자 확인 — apt upgrade 후 필요하다고 해서 수동
    재부팅. (08-13 건은 미확인이나 같은 패턴으로 추정.)

## 이전 작업 (2026-07-30 00:05 — 격리 17h 결과 확인, devlog 041 §8)

**실험 성공.** 세 갈래가 같은 방향을 가리킨다.

| 지표 | 기대값 | 관측 | 우연일 확률 |
|---|---|---|---|
| 호스트 MCE 패닉 | 4.5건 | **0** | 1.1% |
| LLM HTTP 500 | 6.5건 | **0** | 0.15% |
| 엔진 재시작 | ~9회 | **0** | — |

- **호스트**: uptime **20h00m** = MCE 시대 최장(이전 10h47m). `/var/crash` 에
  새 디렉터리 0건. 격리 이후 순수 무크래시 **17h07m**.
- **⭐ 세그폴트도 같이 멈췄다** (설계 시 기대하지 않은 결과, MCE 보다 강한 증거):

  | | 기간 | 요청 | 에러 | HTTP 500 |
  |---|---|---|---|---|
  | 격리 전 | 07-27 07:48 ~ 07-29 06:58 (47.2h) | 5,321 | 160 | **24** |
  | 격리 후 | 07-29 06:58 ~ 07-30 00:05 (17.1h) | 1,441 | **0** | **0** |

  마지막 500 이 **07-29 04:22:50**, 7초 뒤 `llm` 재시작(`04:22:57`) — 격리보다
  2.5h 앞선다. 이후 `RestartCount=1` 그대로, **엔진 연속 가동 19h43m**.
  (에러 160건 = 500 24건 + `http=0` 136건. 후자는 재시작 60~90초 창의 연결
  실패로 보이며 1:5.7 비율이 그 해석과 맞음. 판정은 500 숫자만 사용.)
- **부하 교란 없음**: 11h~23h 매시간 요청 ~100건 / 생성 ~81,000토큰,
  GPU1 95~100% / 228W, load 2.0~2.1 — 크래시 구간과 동일.
  ⚠️ 단 **07:00~10:45 의 3h47m 은 부하 공백**(PaperMeister 재시작 전)이라
  증거에서 할인해야 함. 위 확률은 그걸 반영 안 한 낙관값.
- **의미**: 040 의 통합 가설("하나의 열화 CPU 가 두 증상 모두")이 **코어 5 를
  떼니 둘이 동시에 멈추는** 것으로 입증됨. 039 의 AWQ/Marlin 가설 완전 종결.
- **증명하지 않는 것**: "다이 전체로 번지는가". CPU 4 에서 2건 나왔으므로
  CPU 교체 계획은 유효. 얻은 것은 **준비할 시간**.

## 방금 한 작업 (2026-07-29 — MCE 12건 전수 분석 + 코어 격리, devlog 041)

세부 `devlog/20260729_041_mce_localized_to_core5_and_cpu_offlining.md`.

- **발단**: 사용자가 "오늘은 오래 잘 돌고 있네" 라고 했는데 실제 uptime 은
  2시간이었고 마지막 크래시가 **2시간 전**이었다. 038 에서 겪은
  "watchdog 이 사고를 은폐한다" 구조가 그대로 반복.
- **040 이후 크래시 12회** (07-27 09:04 ~ 07-29 04:03).
  **MTBF 3.8h / 중앙값 1h36m**, 최단 13분. 12건 중 11건 MCE 확인
  (07-28 15:00 건은 `KDUMP_NUM_DUMPS=5` 로테이션으로 소실).
- **시그니처 12건 전부 동일**: `Bank 0: b200000000070005`
  (3건은 `f2…` = **OVER 비트**, 같은 에러 연속 발생 오버플로).
- **⭐ 코어 국소화**: 에러 CPU 가 **CPU 5 ×10 / CPU 4 ×2 / 나머지 0**.
  `/proc/cpuinfo` 로 `CPU n → 물리 코어 n`, HT 형제는 `n+8` 확인.
  로그의 `[ C13 ]` 은 **기록한** CPU, `CPU 5:` 가 **에러 낸** CPU.
  040 의 "코어 4·5 가 가장 따뜻" 관측과 같은 곳.
- **부하 무관 입증**: 07-28 04:12 건만 커널 모드(`CS=0x10`)이고 RIP 가
  `intel_idle_ibrs+0x8d` — **C-state 진입 중에도 죽는다.** 나머지 11건은
  `CS=0x33` 유저스페이스(vLLM). "LLM 부하/발열 탓" 가설 폐기.
- **rasdaemon 이틀간 `mce_record` 0건** — CE 가 아예 없고 곧바로 치명적
  UC 로 간다. → **CE 축적 관측 전략은 무의미** (040 의 백로그 2번 종결).
- **적용**: `sudo chcpu -d 4,5,12,13` → `0-3,6-11,14-15` (16→12스레드,
  load 2.0 이라 영향 없음). 06:58:33 UTC 커널 로그로 확인.
- **영속화가 실험 성립 조건** — `chcpu` 는 재부팅에 안 남는데 이 박스는
  3.8h 마다 리셋되므로, 놔두면 다음 크래시에 코어가 되살아나 실험이 스스로
  무효화된다. `/etc/systemd/system/offline-bad-cores.service` (oneshot,
  `RemainAfterExit`, `ExecStop` 으로 복구) enable 완료.
  `chcpu -d` 는 이미 오프라인이면 **exit 0** 이라 재실행 안전.
  커널 cmdline·BIOS 로는 "특정 인덱스만 끄기" 표현 불가 → 유닛이 유일 수단.
- **판정표** (지수분포, MTBF 3.8h 기준):
  8h 무크래시=우연 12% / **12h=4%** / **24h=0.1%**.
  기준 시각은 `uptime` 이 아니라 **06:58:33 UTC**.
- **부가 — apport `.crash` 에서 dmesg 뽑는 법 확립**: `/var/crash/*.crash`
  는 **0644 라 sudo 없이 읽힌다**(`dmesg.*` 는 0600). `VmCoreDmesg: base64`
  는 **줄마다 독립 base64 블록** → 디코드해 이어붙이면 gzip.
  vmcore 가 로테이션돼도 dmesg 는 남아서, 이번 전수 분석이 이걸로 가능했다.

## 이전 작업 (2026-07-27 — 프리즈 4회 발견 + forensic 인프라 구축)

상태 점검 중 **2026-07-26 하루에 호스트가 4번 freeze** 했고 watchdog 이
매번 자동 리셋한 것을 발견. 사용자는 인지 못 한 상태였음 (70~100초 만에
복구돼서 밖에서 보면 무사고). devlog 026 금요일 프리즈와 동일 시그니처.
세부 `devlog/20260727_038_silent_freezes_and_kdump_enablement.md`.

- **프리즈 시각 (UTC)**: 04:17:29 / 04:42:27 / 06:26:53 / 19:26:30.
  부팅 간격 100s / 70s / 86s / 79s = watchdog 트립 + POST 패턴.
  직전 3일(07-23 18:37 ~ 07-26 04:17)은 안정이었음.
- **죽을 때 로그**: 4번 다 1분 주기 `ocrserver-metrics.service` 의
  "Finished" 한 줄 뒤로 **아무것도 없음**. shutdown 없음, panic/oops 없음,
  **Xid/NVRM 없음**, MCE 없음, OOM 없음. `metrics.db` 도 마지막 샘플까지
  평탄 (load ~2.0, mem 10GB, gpu0 0%/41°C, gpu1 100%/78°C). 선행 신호 0.
- **동시간대 vLLM EngineCore 크래시 9회** (03:15~20:05). 컨테이너
  RestartCount=2, restart 정책으로 자력 복구. 프리즈와 **인과 미확정** —
  크래시→프리즈 3건, 크래시만 3건, 프리즈만 1건으로 선후 불일정.
  → 이 건은 같은 날 **devlog 039** 로 따로 파고들었음 (아래 참조).
- **핵심 발견 — vmcore 체인이 3군데 다 끊겨 있었음** (그래서 026 이후
  지금까지 원인 규명이 계속 막혔던 것):
  1. `USE_KDUMP=0` (Ubuntu 기본값) → `kexec_crash_loaded=0`.
     `kdump-tools.service` 는 `active (exited)` 로 **멀쩡해 보이지만**
     `/etc/init.d/kdump-tools` 가 `[ "$USE_KDUMP" -ne 0 ] || exit 0` 로
     빠져나가고 있었음. **서비스 status 로 판단하면 속는다.**
  2. `hardlockup_panic=0` → 조용한 프리즈가 panic 으로 전환 안 됨 →
     kdump 트리거 자체가 발생 안 함. 우리 증상에 가장 결정적.
  3. HW watchdog `timeout=10s` < 하드락업 판정 시간(~20s) → 1·2 를 고쳐도
     판정 전에 리셋되는 **구조적 불가능** 상태. `max_timeout=613` 확인.
- **적용 완료 + 검증**: `USE_KDUMP=1` + `KDUMP_NUM_DUMPS=5`,
  `/etc/sysctl.d/60-lockup-panic.conf` (`hardlockup_panic=1`,
  `panic_on_oops=1`, `panic=60`), watchdog `RuntimeWatchdogSec=10s→180s`.
  → `kexec_crash_loaded=1`, `timeout=180`, `kdump-config status` =
  **ready to kdump**. 컨테이너 5개 무영향.
  `softlockup_panic` 은 **의도적 제외** (GPU 24/7 부하 중 오탐 재부팅 위험).
- **커널 범프 내성 확인**: 037 의 wdat_wdt 함정이 kdump 엔 해당 없음.
  `kdump-config load` 가 매 부팅 `manage_symlinks` 로 `KVER=$(uname -r)`
  기준 심볼릭 링크를 재생성 → 커널 올라가도 자동 추종.
- **메모리 정정 2건** (기존 기록이 틀렸음):
  - watchdog timeout "30초 read-only, 변경 불가" → **오류**. 실제 10초였고
    `max_timeout=613`, `RuntimeWatchdogSec` 으로 변경 가능 (180s 검증 완료).
  - `bootstatus != 0 = 트립 흔적` → **이 보드에선 성립 안 함**. 리셋 4회
    후에도 계속 `0`. `0` 보고 "트립 없었다" 결론내면 정반대로 틀림.
    대신 `journalctl --list-boots` + 각 부팅 마지막 줄을 쓸 것.
- **한계**: CPU 하드락업이면 잡히지만 PCIe fatal / CPU 완전 정지면 NMI 가
  안 떠서 vmcore 없이 리셋됨. 07-26 프리즈가 어느 쪽인지는 **아직 미상**
  (양쪽 다 무로그). 다음 프리즈 후 `/var/crash` 가 비었으면 후자로 판정하고
  netconsole / serial console 로 넘어갈 것.
- **✅ end-to-end 검증 통과** (05:04, OCR/LLM 유휴 시점에 sysrq 강제 panic):
  - `/var/crash/202607270505/` 에 **vmcore 449M** + dmesg 158K 확보.
    `file(1)` 이 "Flattened kdump compressed dump v6" 로 정상 인식.
  - 백트레이스 그대로: `write_sysrq_trigger → __handle_sysrq →
    sysrq_handle_crash → panic → vpanic`
  - 타임라인: panic 05:04:03 → 캡처커널 부팅완료 05:05:14(**71초**) →
    덤프완료 05:05:43(**29초**) → 정상부팅 05:06:34. **총 2분 31초.**
  - 재부팅 후 kdump 자동 재무장, 컨테이너 5개 자동 복귀 확인.
- **⚠️ 검증에서 드러난 마진 부족 → watchdog 180s→300s 재상향 (적용 완료)**:
  panic~덤프완료가 **100초**인데 (캡처 커널 단일 CPU 부팅에만 71초),
  systemd 는 timeout/2 주기로 ping 하므로 프리즈 시 잔여가 90~180초
  균등분포 → **약 11% 확률로 덤프가 잘림**. 300s 로 올려 잔여 150~300초
  확보. 검증: `/sys/class/watchdog/watchdog0/timeout` = **300**.
  교훈: **캡처 커널 부팅 시간이 덤프 시간보다 길다** — 타임아웃 산정 시
  덤프 시간만 계산하면 부족.
- **⚠️ 미해결 — 커널 디버그 심볼 없음**: `crash` 는 설치돼 있으나
  **ddebs 에 7.0.0-28 이 없음** (보유: -14 / -15 / -22 / -26 뿐, apt 로 재확인).
  ddebs 저장소는 등록해 둠 (`/etc/apt/sources.list.d/ddebs.sources` +
  `ubuntu-dbgsym-keyring`) — -28 이 올라오거나 다음 커널 범프 때 자동 인식.
  **단 이게 프리즈 대기를 막지는 않음**: 커널이 kallsyms 로 백트레이스를
  이미 심볼화해서 dmesg 에 찍으므로(위 sysrq 결과가 증거) 원인 규명에는
  대개 충분하고, vmcore 는 나중에 심볼 구해서 분석 가능.
- makedumpfile 이 커널 7.0.0 미지원 경고 출력
  (`The kernel version is not supported`). 덤프는 유효하게 나왔으나
  `-d 31` 페이지 필터링이 최적 아닐 수 있음.

## 이전 작업 ② (2026-07-27 — EngineCore 세그폴트 추적, devlog 039)

038 의 "EngineCore 크래시 9회" 를 마저 판 것. 세부
`devlog/20260727_039_enginecore_segfault_memory_corruption.md`.

- **먼저 038 오진 정정**: "크래시 로그가 logrotate 로 유실" 은 **틀렸음**.
  로그는 단일 `json.log` 37.6MB 에 06-24~07-27 **195,954줄 전부 온전**.
  로테이션 설정 자체가 없었음. 진짜 원인은 **`docker logs` CLI 가 같은
  파일에서 매번 다른 부분만 반환**한 것 (전체=06-24~06-25 /
  `--tail 100000`=07-11~07-23 / `--since` 07-26=0줄, 0.08초 즉시 반환).
  **`docker logs` 를 로그 유무 판정에 쓰지 말 것.** 원본 직접 읽기:
  ```bash
  CID=$(docker inspect ocrserver-llm-1 --format '{{.Id}}')
  docker run --rm -v /var/lib/docker/containers:/c:ro nginx:alpine \
    cat /c/$CID/$CID-json.log > llm_raw.jsonl
  ```
- **확인된 사실**: EngineCore 는 **SIGSEGV** 로 죽고 있음
  (`!!!!!!! Segfault encountered !!!!!!!`). 33일치 로그에서 **10건**.
- **결정적 소견 — 메모리 손상 시그니처**: 10건의 충돌 지점이 **전부 다름**.
  참조카운트(`Py_DECREF`/`subtype_dealloc`), 모듈 임포트
  (`import_ensure_initialized`), **에러 문자열 포맷**(`_PyErr_FormatV`),
  torch 디스패치(`c10::Dispatcher::callBoxed`), 텐서 해제
  (`THPVariable_clear`) 등 서로 무관한 곳. `Py_INCREF`/`Py_TYPE` 반복 등장
  = 포인터 역참조 중 사망. **코드 버그면 같은 자리에서 반복해 죽는다** —
  사방에서 죽는 건 메모리 손상 패턴.
- **두 번째 실패 유형**: 07-26 04:13:31 은 세그폴트가 아니라 C++ 예외 —
  `c10::Error: self->cdata.use_count() == 1 INTERNAL ASSERT FAILED at
  python_variable.cpp:3623` (`THPVariable_clear`). 이것도 refcount 무결성
  실패라 같은 영역을 가리킴.
- **입력과 무관**: 500 유발 요청 크기(1,893~4,351자)가 정상 분포
  (p50 2,783 / p90 4,693 / max 10,601) 안에 완전히 들어감. 확률적 발생.
- **모델 교체와 강한 상관** (같은 GPU 에서의 자연 실험):
  | 기간 | 모델 | 요청 | 500 | 비율 |
  |---|---|---|---|---|
  | ~06-24 | Qwen3-14B fp16 | 8,901 | 1 | 1/8,901 |
  | 06-24~ | Qwen3-32B-AWQ | 44,449 | 39 | 1/1,140 |

  **약 8배 상승.** 첫 세그폴트 06-25 16:10, 모델 교체 06-24. 이 기간
  GPU·이미지(05-08 생성분 불변)·워크로드 모두 동일.
- **Chandra 비교는 무효**: OCR 이 06-09 부터 7주째 유휴라 chandra 는 일을
  안 하고 있음(비교군 불가). 게다가 **chandra 도 vLLM**(0.21.0). 현 구성상
  "vLLM vs Chandra" 와 "GPU1 vs GPU0" 가 완전히 교락돼 관측만으론 분리 불가.
- **관측 사각지대 2곳 확인**:
  - **호스트 RAM non-ECC 확정** — `dmidecode`: `Error Correction Type: None`.
    Samsung M378A4G43MB1-CTD 32GB ×3 (A0/B0/D0, C채널 공석 = 비대칭 구성).
    EDAC 미노출 → 비트 플립이 어디에도 안 찍힘.
  - **GPU ECC 두 장 다 Disabled** → ECC 카운터 전부 `[N/A]`.
  - Xid 0건, NVLink 에러 0, CUDA 에러/OOM 없음.
- **⭐ 작업량 정규화 후 결론이 바뀜 (하드웨어 불변 전제)**: 보드/CPU 교체는
  프로젝트 시작 전이었고 OS 도 그때 새로 설치(05-11) → **관측된 모든 사건이
  동일 하드웨어 위**. 메모리도 첫 부팅부터 `3/8 slots`, 29회 부팅 내내 동일.
  하드웨어가 불변이면 하드웨어는 **변화(급증)** 를 설명 못 함. 남은 설명인
  "더 많이 돌려서 더 많이 죽었다"(노출량)도 아래처럼 부정됨:

  | | 요청 | 생성토큰 | 엔진가동 | 크래시 | 토큰/크래시 | 가동h/크래시 |
  |---|---|---|---|---|---|---|
  | 14B fp16 | 8,473 | 309만 | 46.8h | 1 | 3,096,837 | 46.8h |
  | 32B-AWQ | 33,907 | 2,064만 | 265.2h | 39 | **529,373** | **6.8h** |

  토큰 6.7배·시간 5.7배 늘었는데 크래시는 39배 → **정규화 후에도 약 6배**.
- **호스트 RAM 가설 반증**: `metrics.db` 기준 평균 호스트 RAM 이
  14B **16,110MB** → 32B-AWQ **10,320MB** 로 **감소**. "메모리를 많이
  건드릴수록 불량 셀을 밟는다" 는 논리의 예측과 정반대 → 세그폴트의
  주범은 호스트 RAM 이 아님.
- **결론: 문제가 둘이다. 분리 추적할 것.**

  | | 호스트 프리즈 | EngineCore 세그폴트 |
  |---|---|---|
  | 시기 | 05-22(14B), 07-26×4(32B) — 두 시대 모두 | 사실상 32B 시대만 |
  | 모델 상관 | 없음 | 강함 (정규화 후 6배) |
  | 주 용의자 | 하드웨어 기반 (RAM/PSU/보드) | **AWQ/Marlin 커널** |
  | 문서 | devlog 038 (kdump 로 vmcore 대기) | devlog 039 |
- **DIMM 4장 중 1장 미인식** (별건): `CPU1_DIMM_C0` 가 `No Module Installed`.
  **첫 부팅부터** 그랬고 29회 내내 동일 → 최근 고장 아님. 미인식 스틱은
  주소공간에 없어서 그 자체로 손상을 일으키진 않음. **BIOS 가 F1/2017-07-04
  출시 초기 펌웨어**라 메모리 트레이닝 미숙 가능성 있음(스틱 불량이 아닐 수도).
  이 박스엔 접촉불량 전례 있음(034/035 NVLink 브리지) → 재장착 먼저 시도.

> ⚠️ **이 절(②)의 결론은 devlog 040 에서 철회됨.** "AWQ/Marlin 커널 유력"
> 도, "프리즈와 세그폴트는 별개" 도 무효. 아래 ③ 을 볼 것.

## 이전 작업 ③ (2026-07-27 오전 — 첫 vmcore 확보, 원인 CPU MCE 확정, devlog 040)

**kdump 가 설치 당일 첫 실전 프리즈를 캡처했다.** 038 에서 고쳐 둔 3-고리가
실제로 작동했다.

```
boot -2  07-27 05:06:34 → 09:02:42   ← 5번째 프리즈 (가동 3h56m)
boot -1  07-27 09:03:28 → 09:03:55   ← 캡처 커널 (27초)
boot  0  07-27 09:04:45 →            ← 정상 복귀   (총 다운타임 2분 3초)

/var/crash/202607270903/dump.202607270903   427MB   ← 첫 실물, 보존할 것
```

- **사인**: `Kernel panic - not syncing: Fatal machine check`.
  `MCi_STATUS=0xb200000000070005` → **UC=1, PCC=1(Processor Context Corrupt),
  ADDRV=0, MCACOD=0x0005(internal parity), Bank 0 = IFU(명령어 인출 유닛)**.
  CPU 4, SOCKET 0, `RIP CS=0x33`(유저스페이스 실행 중).
- **`ADDRV=0` = 연관 메모리 주소 없음 → DRAM 에러가 아니다.**
  EDAC 도 전 기간 무에러. **DIMM 가설은 배제.**
- **과열 아님**: 전 부팅 통틀어 스로틀/`temperature above threshold` 0건,
  Package 47C, max MHz 4500 = i7-7820X 정격(오버클럭 흔적 없음).
  단 VRM/보드 온도는 `gigabyte-wmi: No temperature sensors usable` 라 관측 불가.
- **하드웨어 실체**: CPU 가 Xeon 이 아니라 **중고 i7-7820X (소비자용 HEDT)**,
  보드 X299 AORUS Gaming 3 Pro, **BIOS F1 / 2017-07-04 = 출시 당일 펌웨어**.

**그리고 같은 날 오전 09:50:48 · 09:57:38 에 세그폴트 2회**(사용자가 502 로
인지, 도커가 자동 재시작). 이때 호스트는 멀쩡. 요청 수로 정규화하니:

| 구간 | 요청 | 세그폴트 | /1k req |
|---|---|---|---|
| 06-25 ~ 06-28 | 16,464 | 3 | 0.182 |
| **07-23 ~ 07-24** | **12,346** | **0** | **0.000** |
| 07-25 ~ 07-27 | 5,412 | 9 | **1.663 (9.1배)** |

**07-23 은 전 기록 중 가장 바쁜 날(10,217건)인데 크래시 0건.** 그런데 기동
설정은 40여 회 재시작 내내 완전히 동일하다 —
`vLLM 0.20.2 / Qwen3-32B-AWQ / quantization=awq_marlin / MarlinLinearKernel`.
**정적 소프트웨어 버그는 스스로 9배 나빠지지 않는다.**

→ **039 철회 2건**: ① AWQ/Marlin 커널 가설 (설정 불변인데 2차 점프가 있었고,
MCE 도 설명 못 함) ② 프리즈/세그폴트 분리 (하나의 열화 CPU 가 둘 다 설명).
039 의 "32B 전환 후 6배" 는 `--enforce-eager` × 레이어수 40→64 로 **호스트
CPU 명령어량이 급증**한 것으로도 똑같이 설명된다.

- **rasdaemon 도입** (09:16, `active`/`enabled`). CE(정정 가능 MCE) 상시 기록
  시작. **첫 50분간 `mce_record` 0건** — 관측 기간이 짧아 해석 보류.
  `ras-mc-ctl --errors` 는 `signal_event` 스키마 불일치로 죽으니
  `sqlite3 /var/lib/rasdaemon/ras-mc_event.db "select * from mce_record ..."` 로 볼 것.

## 이전 작업 (2026-07-23 — 드라이버 버전 불일치 복구 + 재발 방지)

호스트 리부팅(~09:24) 직후 `unattended-upgrades` 가 NVIDIA 드라이버를
`595.71.05 → 595.84` 로 자동 업그레이드 → 로드된 커널 모듈(구)과 userspace(신)
**Driver/library version mismatch** → GPU 컨테이너(chandra-a, llm) 전면 다운.
`unattended_upgrades_docker` gotcha 의 드라이버 변종. 세부
`devlog/20260723_037_nvidia_driver_mismatch_unattended_upgrade.md`.

- **복구**: `sudo reboot` 로 로드 모듈을 595.84 로 정렬 → compose restart 정책
  으로 전 컨테이너 복귀. **검증 완료** (리부팅 후 uptime 몇 분 시점):
  - `nvidia-smi` 595.84, NVML 595.84 일치. 두 GPU 정상, 두 `VLLM::EngineCore`
    프로세스(chandra-a GPU0, llm GPU1) 기동.
  - 컨테이너 전부 Up. cold start: llm ~1.5분, chandra-a ~6분 후 둘 다 healthy.
  - 운영 경로(nginx:8080) `/health` 200, `/llm/health` 200,
    `/api/services._meta` mode=`llm+ocr`, llm_model=`Qwen/Qwen3-32B-AWQ`.
- **재발 방지 (적용 완료)**: `/etc/apt/apt.conf.d/52-nvidia-blacklist` 신설 —
  `unattended-upgrades` 가 `nvidia-` / `libnvidia` / `linux-firmware-nvidia`
  자동 업그레이드 못 하도록 blacklist. `apt-config dump` 로 병합 확인.
  단 blacklist 는 **자동** 업그레이드만 막음 — 수동 `apt upgrade` 는 여전히
  드라이버를 올리므로 드라이버 갱신은 계획된 리부팅과 함께만.
  주의: 패턴 `nvidia-` 가 `nvidia-container-toolkit` 도 함께 고정.
- **2차 회귀 — 하드웨어 watchdog (같은 리부팅)**: 같은 리부팅이 커널을
  7.0.0-27 → **7.0.0-28** 로도 범프 → 커널이 배포하는 per-kernel denylist
  (`/usr/lib/modprobe.d/blacklist_linux_7.0.0-28-generic.conf` 의
  `blacklist wdat_wdt`)를 systemd-modules-load 가 존중 → `/dev/watchdog0`
  미생성, devlog 026 watchdog 사망. **수정 완료**: `modules-load.d` 대신
  oneshot 서비스(`/etc/systemd/system/wdat-watchdog-load.service`)가
  `wdat_wdt` 를 **by-name modprobe**(blacklist 우회)로 강제로드. enable 완료,
  state=active/bootstatus=0/WatchdogDevice=/dev/watchdog0 검증. 커널 범프
  내성 확보. 메모리 `reference_watchdog_setup.md` 갱신.

## 이전 작업 (2026-06-24 오후 — NVLink/27B/LLMx2)

NVLink 복구(브리지 재안착) 확인 → 034 에서 보류했던 Qwen3.5-27B-dense 를
TP=2 로 재실측 → 그래도 미채택 → 부산물로 /status 에 LLMx2 모드 추가.
세부 `devlog/20260624_035_*` (NVLink 복구), `036_*` (27B 재실측 + LLMx2).

- **NVLink 복구**: 전원 off → 브리지 재장착 → on. `topo -m` NODE→**NV2**,
  4서브링크 25.781 GB/s, `nvlink -e`=0, dmesg sublink Error 소멸. 근본 원인
  브리지 접촉 불량 확정. 정상값 기준: `topo -m`=NV2, `nvlink -e`=0.
- **27B dense TP=2 재실측**: OOM 은 풀림(각 GPU 25.68 GiB). 하지만 aggregate
  **12.85 tok/s** (현 32B-AWQ 20.2 보다 ~37% 느림) + GPU 2장 점유(OCR 중단)
  + 콜드스타트 ~13분. GDN/mamba 하이브리드+멀티모달이라 무거움. **미채택**,
  034 판단 실측 재확인. → 32B-AWQ 단일 GPU 가 여전히 최적.
- **/status LLMx2 모드** (wrapper **0.2.2 → 0.2.3**): LLM 이 두 GPU(TP=2)를
  점유하는 형상을 표시. compose llm 의 `--tensor-parallel-size`/`device_ids`
  개수로 GPU 수 파싱(`_parse_llm_gpus`) → `_mode_from_probes` 가 n==0 &
  llm_ok & gpus>=2 면 `llmx2`. status.html 칩 "LLM×2 (2 GPU)".
  `_meta.llm_gpus` 노출. 현 compose 는 단일 GPU 라 칩 표시는 향후 TP=2 LLM
  배포 시 자동. wrapper+llmwrapper 둘 다 0.2.3 recreate.

## 이전 작업 (2026-06-24 오전 — LLM 모델 업그레이드)

`llm` 서비스 모델을 **Qwen3-14B(fp16) → Qwen3-32B-AWQ(int4)** 로 교체. OCR
은 안 건드림 (듀얼 분할 그대로). 이미지/wrapper 변경 없음 — compose 의 `llm`
command 모델 인자만 변경.

- **선정 근거 (실측 A/B)**: RTX 8000(Turing sm_75) 단일 GPU 에서 3개 후보를
  vLLM 0.20.2 같은 이미지로 실측:
  - **Qwen3.5-35B-A3B-GPTQ-Int4 (MoE)**: ✅ 기동되나 콜드스타트 ~11분
    (멀티모달 비전타워 warmup + GDN/FlashInfer JIT), A/B 에서 6건 중 1건
    HTTP 500, 처리량 ~15 tok/s. 탈락.
  - **Qwen3.5-27B-GPTQ-Int4 (dense)**: ❌ 로드 중 CUDA OOM. int4 로 안 덮인
    부분(비전타워+GDN)이 fp16 으로 올라가 ~47GB 초과, 단일 48GB 에 안 들어감.
    `--max-num-seqs 2` + expandable_segments 도 동일 OOM. TP=2 면 들어가지만
    두 GPU 점유 → OCR 전면 중단이라 부적합.
  - **Qwen3-32B-AWQ (표준 트랜스포머)**: ✅ 채택. 로드 ~74초, 6/6 성공,
    한국어 요약/메타추출 품질 우수.
- **속도 핵심 발견**: `llmserver.db` 실제 메타추출 프롬프트 6건으로 동일
  하네스 측정 → **14B-fp16 18.5 tok/s vs 32B-AWQ 20.2 tok/s**. 32B 가 오히려
  ~9% 빠름. 디코딩은 메모리 대역폭 병목이라 int4(토큰당 ~18GB 읽기) 가
  fp16 14B(~28GB) 보다 적게 읽어서. 즉 **속도 손해 없는 업그레이드**.
  (DB 과거 14B 실측 18.5 tok/s 와 통제 벤치 18.5 일치 → 방법론 검증됨.)
- **품질**: 14B/32B/35B 모두 메타추출은 정확(한국어 문서 포함). 32B 는 DOI
  접두사 정리 등 미세 개선. 실제 워크로드(서지 메타추출) 는 14B 로도 이미
  충분했고, 32B 의 진짜 이점은 어려운 케이스/요약/챗 헤드룸.
- **배포 절차**: dev tree `docker-compose.yml` 의 llm command 모델 인자만
  수정 → `/srv/ocrserver/` 로 cp → `docker compose --project-directory
  /srv/ocrserver --profile llm up -d --force-recreate llm`. served-model-name
  은 `qwen` 유지 → 클라이언트(PaperMeister 등) 코드 무변경.
- **검증**: `/llm/health` 200(46초), 운영 경로(nginx→llmwrapper→vllm) 로
  `model:"qwen"` 샘플 추론 정상, llmwrapper 가 DB 기록 정상(qwen/ok/2111ms).
- **/status 페이지 동적화 (wrapper 0.2.1 → 0.2.2)**: status.html 에
  `Qwen3-14B` 가 하드코딩돼 있어 stale. 매번 안 고치도록 동적화 — main.py
  의 compose 파서(`_refresh_compose_cache`)가 `llm` 서비스 command 의 첫
  non-flag 토큰을 모델명으로 뽑아 `/api/services._meta.llm_model` 로 노출,
  status.html 이 그걸로 `#llmModelShort/#llmModelFull` 채움. 앞으로 모델
  교체 시 compose 만 바꾸면 페이지가 자동 반영. wrapper + llmwrapper 둘 다
  0.2.2 로 recreate (같은 이미지 공유, 드리프트 방지).
- **모델 캐시**: `Qwen3-32B-AWQ` 는 `/srv/ocrserver/hf_cache` 에 받아둠.
  테스트로 받은 `Qwen3.5-35B-A3B-GPTQ-Int4`(~18GB) / 일부 27B 메타데이터도
  캐시에 남아있음 — 디스크 정리 시 후보.
- **✅ 해결 — NVLink 복구** (devlog 034 진단 → 035 복구): 전원 off →
  NVLink 브리지 재장착 → 전원 on (034 의 1순위 권고). `topo -m` 이
  NODE(PCIe) → **NV2**(bonded 2×NVLink) 로 복구, 4서브링크 모두
  25.781 GB/s, `nvlink -e` 에러 카운터 0, dmesg sublink Error 소멸. 근본
  원인 = 브리지 접촉 불량 확정. 이제 **TP=2 큰 모델 재시도 가능** (034 에서
  PCIe 폴백 때문에 보류했던 27B dense / MoE 등). 정상값 기준: `topo -m`=NV2,
  `nvlink -e`=0.

## 이전 작업 (2026-06-09)

LLM (`/llm/*`) 트래픽을 기록할 수 있게 wrapper 코드베이스에 LLM proxy
모드를 합치고, OCR 결과에 빈 페이지 있을 때 client 가 강제로 다시 OCR
시킬 수 있게 `POST /ocr` 에 `force` 옵션 추가. 세부
`devlog/20260609_032_llm_proxy_and_force_flag.md`.

- **구조**: 같은 이미지 (`honestjung/ocrwrapper:0.2.1`) 를 두 컨테이너로
  띄움. `wrapper` (`WRAPPER_ROLE=ocr`, 기본) 는 기존 OCR + 대시보드 +
  `/api/llm/*` (조회용, LLM DB RO). `llmwrapper` (`WRAPPER_ROLE=llm`,
  compose profile `[llm]`) 는 `/v1/*` proxy + 기록 전담. event loop /
  DB 분리로 OCR 큐가 LLM streaming proxy 의 어떤 stall 에도 영향받지 않게.
- **DB**: `data/llmserver.db` (WAL) 신규. llmwrapper RW, wrapper RO.
  `llm_requests` 테이블 — submitted/completed/model/endpoint/client_ip/
  request_json/response_text/prompt_tokens/completion_tokens/total_tokens/
  latency_ms/http_status/status/error/streamed. 본문은 65KB 로 truncate.
- **라우팅**: 외부 URL 그대로 (`/llm/v1/chat/completions`). nginx `/llm/`
  upstream 만 `llm:8000` → `llmwrapper:8000`. SSE 위해 `proxy_buffering
  off` + `proxy_request_buffering off`. `/llm/health` 만 별도 location
  으로 vllm 직결 (`/status` 가 실제 백엔드 health 보려면 필요).
- **SSE streaming**: chunk 통과 + 누적 패턴. `aiter_lines()` 로 라인 단위
  forward, `data: {...}` 의 `delta.content` 누적, vllm 마지막-1 chunk 의
  `usage` 객체 캡처. 종료 시 `asyncio.create_task(db_llm_insert(...))` —
  finally 에서 직접 await 하면 client_abort 시 GeneratorExit race.
  `client_abort` 도 status 로 기록.
- **force flag**: `POST /ocr` 의 `force: bool = Form(False)`. True 면
  `db_find_existing_by_hash` + `db_find_done_by_filename` 둘 다 skip,
  새 `job_id` 로 전체 OCR. 기존 row 보존, 다음 dedup 에선 새 잡이
  최신이라 우선. 응답에 `forced: true` 포함. 빈 페이지 판정 (whitespace-
  only 포함) 은 client 책임.
- **검증**:
  - non-streaming chat: status=ok, 15/50/65 토큰, 2813ms
  - streaming 정상: status=ok, 9/10/19 토큰, usage chunk 캡처
  - streaming 중단: status=client_abort
  - `/api/llm/stats?range=24h` 통계 정상, `/status` 의 LLM 카드 24h row +
    최근 요청 리스트 노출
  - POST /ocr 같은 파일 → cached:true / force=true → 새 job_id

- **배포**: wrapper image `0.1.14` → `0.2.1`. 큐 비어 있는 상태에서
  recreate, in-flight 잡 영향 0. nginx 는 single-file bind mount inode
  함정 회피 위해 `--force-recreate`.

## 이전 작업 (2026-05-28 밤)

큰 PDF (Stewart 1773p) 제출 시 대시보드가 4분 이상 먹통이던 문제 해결.
세부 `devlog/20260528_031_per_page_render_in_worker.md`.

- **원인**: `_run()` 이 PDF 전체 페이지를 upfront 로 PyMuPDF render +
  base64 list 에 쌓아두고 OCR 시작. 1773p = 단일 thread to_thread 에서 ~9분
  GIL convoy → 이벤트 루프 starve.
- **수정**: `_render_pdf` 제거, `_pdf_page_count` (페이지 수만) +
  `_render_one_page` (단일 페이지) 로 분리. `_ocr_page` 가 자기 페이지를
  `_sem` 슬롯 안에서 직접 render → chandra POST. render 동시성이 OCR
  세마포어 (12) 와 자연 일치.
- **왜 GIL convoy 안 일어나나**: chandra 25s/page, render 0.3s/page → 어느
  순간이든 12 슬롯 중 0-1개만 render 중, 나머지는 chandra await. 동시 render
  스레드 ≈ 1.
- **부가 fix**: `_render_sem` 삭제 (불필요), POST 핸들러의 sha256 +
  fitz.open + 디스크 write 도 `asyncio.to_thread` 화 (POST 동안에도 대시
  보드 응답).
- **배포**: `0.1.13` → `0.1.14`. Stewart 진행 중이었는데 lifespan resume
  으로 45/1773 부터 이어 처리. 다운타임 중 chandra 응답 4개 잡혀서 49
  로 올라옴.

## 이전 작업 (2026-05-28 저녁)

`db_find_done_by_hash` 가 `status='done'` 만 매칭해서, 같은 파일을 처리
중인 동안 재제출하면 **중복 잡** 이 만들어지던 문제. 오늘 Stewart 가
processing 중일 때 PaperMeister 가 재제출 → 두 번째 Stewart 잡이 생겨서
서버 hang 트리거된 사건의 latent 원인.

- 함수 rename: `db_find_done_by_hash` → `db_find_existing_by_hash`
- SQL: `status IN ('done','processing','queued')`, ORDER `(status='done') DESC, submitted_at DESC` (done 우선)
- 응답에 `in_progress: bool` 필드 추가 — 클라이언트가 "그냥 polling 하자" 결정 가능
- failed 잡은 여전히 dedup 안 됨 (재시도 가능 유지)
- client_id scoping 그대로 (다른 client 끼리는 dedup 안 일어남)
- 배포: `0.1.12` → `0.1.13`. 신규 잡 0건 상태에서 무손실 재기동.

## 이전 작업 (2026-05-28 오후)

PaperMeister client 가 큐 깊이 과소계상 (큰 책을 1페이지로 카운트) 으로
12개 큰 PDF 를 동시 제출 → 서버 wrapper recreate 시 lifespan resume 가
12개 모두 동시 render → GIL convoy → wrapper unresponsive 인시던트.
세부 `devlog/20260528_029_total_pages_hint_and_render_sem.md`.

- **변경 (a)**: POST `/ocr` 에 `total_pages: int | None = Form(None)` hint
  파라미터 추가. 주어지면 sync 파싱 스킵, `_jobs`/`db` 에 초기값으로 박음.
  `_run()` 이 `_render_pdf` 결과로 어차피 덮어쓰니까 거짓 hint 자동 보정.
  응답에도 `total_pages` 포함 (클라이언트 첫 poll 불필요).
- **변경 (b, 긴급 추가)**: `_render_sem = asyncio.Semaphore(2)` 도입.
  `_run()` 의 `await asyncio.to_thread(_render_pdf, ...)` 를 감쌈. PyMuPDF
  를 N 스레드 동시 호출 시 GIL convoy 로 이벤트 루프 starve 됨 — 12잡 동시
  resume 이 직접 hang 일으킴. semaphore=2 로 막아도 12잡 동시 resume 자체는
  trigger 가능, 후속 작업 필요 (per-page render).
- **데이터 복구**: Stewart Antarctica (1343/1773 done) 만 'processing'
  유지, 나머지 11잡 (모두 0/N) DB 에서 'failed' 마킹. host python 은
  root-owned DB write 불가 → 1회용 컨테이너로 SQL UPDATE.
- **배포**: `0.1.10` → `0.1.11` (hint) → `0.1.12` (render_sem 긴급 추가).
- **PaperMeister 쪽 fix**: 별도 (다른 리포). `wrapper_submit()` 이 로컬에서
  PyMuPDF 로 페이지 수 미리 계산해서 큐 깊이 계산에 사용 + 서버에 hint
  로 전송. 12잡 동시 제출 재발 방지.

## 이전 작업 (2026-05-28 오전)

PaperMeister 가 60s 타임아웃으로 POST /ocr 이 5건 연속 실패한 인시던트
진단 + 수정. 세부 `devlog/20260528_028_render_in_thread_event_loop_freeze.md`.

- **원인**: `wrapper/main.py:_run()` 이 `async def` 인데 안에서 PDF 전체
  페이지를 동기 루프로 래스터화 (`fitz.get_pixmap` + `tobytes("jpeg")` +
  `base64.encode`). 220p + 518p 큰 잡 두 개가 같은 시간 접수되면서 200+초
  동안 이벤트 루프 freeze → 그 윈도우에 들어온 POST 들이 응답 못 받음,
  nginx 는 client (PaperMeister 60s timeout) 끊긴 후 **499** 로 기록.
- **수정**: 헬퍼 `_render_pdf()` 로 sync 부분 분리, `asyncio.to_thread()`
  로 호출. PyMuPDF C 코드는 GIL 풀어주므로 진짜 병렬 render 가능.
- **부수 발견**: 어제 (devlog 027) 의 nginx 변경 (`/api/` 의 `error_page`
  제거) 이 **실제 nginx 컨테이너에는 적용 안 돼 있었음**. Docker
  single-file bind mount 는 컨테이너 시작 시점의 호스트 inode 를 잡고,
  `cp` 로 호스트 파일 교체 시 새 inode 가 되면 컨테이너는 옛 파일을 계속
  참조. `nginx -s reload` 로도 안 됨. `docker compose up -d --no-deps
  --force-recreate nginx` 로 컨테이너 재기동해야 새 inode 잡힘.
  → `mode-*.sh` 가 reload 로 끝나고 있는 것도 같은 버그에 취약. 별도 fix
  필요 (아래 곧 해야 할 작업 #8).
- **배포**: wrapper `0.1.9` → `0.1.10`, nginx 컨테이너 재기동, lifespan
  resume 으로 in-flight 2 잡 (canadiannaturali 498p + Valent 9p) 이어
  처리.
- **검증**: 배포 후 throughput 30 ppm, /api/stats 5 trials 35-104ms 안정.

## 이전 작업 (2026-05-27)

`/metrics` 페이지의 **6h 탭만** 그래프가 안 나오는 버그 진단 + 수정.
세부 `devlog/20260527_027_api_no_store_and_error_passthrough.md`.

- **증상**: Edge/Chrome 둘 다 6h 탭에서 `SyntaxError: Unexpected token '<'`.
  fetch 가 `<!doctype html>...` 를 200 으로 받음. 1h/24h/7d 는 정상.
- **원인**: ① `nginx.ocr.conf` `/api/` 의 `error_page 502 504 = /__restarting;`
  가 wrapper 잠깐 죽었을 때 HTML 200 응답으로 덮어쓰고, ② 그 응답에
  `Cache-Control` 이 없어서 브라우저가 heuristic 으로 캐싱. 6h 가 metrics
  페이지 기본 active 탭 (`metrics.html:48`) 이라 wrapper 재시작 윈도우에서
  가장 자주 hit → 6h 만 stale HTML 이 캐시 박힘. 다른 탭은 클릭해야 fetch
  되니 그 윈도우를 피해감.
- **수정**:
  - `wrapper/main.py` 에 middleware 추가 — `/api/*` 응답에
    `Cache-Control: no-store` 박음. 페이지 (`/`, `/metrics`, `/static/`) 는
    그대로.
  - `nginx.ocr.conf` / `nginx.llm.conf` `/api/` location 에서
    `proxy_intercept_errors on;` + `error_page` 줄 제거. 이제 wrapper 다운
    중에는 nginx 기본 502 가 그대로 나오고 `fetch().json()` 이 깨끗하게 reject.
    페이지 라우트는 친절 페이지 유지.
- **배포**: 이미지 `honestjung/ocrwrapper:0.1.8` → `0.1.9`. nginx config +
  compose 파일 `/srv/ocrserver/` 에 sync, nginx reload, wrapper recreate.
- **사용자 즉시 우회 (사고 직후)**: Ctrl+F5 / DevTools "Disable cache" 로
  stale 응답 강제 무효화. 사용자 측에서 확인 완료.

## 이전 작업 (2026-05-26)

오늘 세션은 사용자가 화요일 출근해서 "지난주 금요일 OCR 작업 돌려놓고
갔는데 중간에 서버 문제 생긴 것 같다" 고 보고한 인시던트 진단 +
재발 대비 watchdog 활성화. 세부 `devlog/20260526_026_friday_freeze_incident.md`.

- **인시던트 진단**: 금요일 2026-05-22 **10:30:37 ~ 10:30:39 UTC** (KST
  19:30) 윈도우에서 호스트가 hard freeze. ext4 orphan cleanup + systemd
  shutdown 로그 부재로 비정상 종료 확정. 4일간 다운 상태로 있다가 사용자가
  화요일 01:55 UTC 에 파워버튼 하드리셋으로 복구.
- **원인 미상**: NVRM Xid, OOM, MCE, kernel panic 모두 흔적 없음. AC 정전
  아님 (옆 PC 들 멀쩡, 같은 콘센트). GPU 평형 (78/81°C, 100% util, 30분
  ±1°C), load/mem 평탄. 가장 일관된 가설은 NVIDIA 드라이버 deadlock /
  PCIe stall (마지막 2분 page duration p95 130k→184k ms 점프 = 선행 신호
  후보).
- **잡 영향**: in-flight 3개 PDF (Bulat human pose, Neuralangelo, 3D
  Gaussian Splatting) 가 `done_with_errors` 로 마킹. 재업로드 필요
  (dedup hit 안 됨).
- **forensic 패턴 정립**: 4개 로그 소스 (`metrics.db` timer, journald
  timer, chandra-b stdout, `pages.completed_at` 이벤트) cross-check 로
  freeze 를 2초 윈도우까지 좁힘. **이벤트 기반(pages) 이 timer 기반보다
  훨씬 정밀.** 다음 freeze 진단 시 같은 방법 적용.
- **/metrics 그래프 quirk 확인**: AVG 시리즈(GPU/load/mem)는 빈 bucket =
  None → gap 표시, COUNT 시리즈(pages/jobs)는 빈 bucket = 0 → 0 라인
  표시. 호스트 다운 기간을 시각적으로 헷갈리게 보이는 부수효과. 코드는
  `wrapper/main.py:285-289`. 일단 인지만, 수정은 후순위.
- **watchdog 활성화 (재발 대비)**: `wdat_wdt` (ACPI WDAT, INTEL SKL
  레퍼런스) → `/dev/watchdog0` 활성. systemd `RuntimeWatchdogSec=10s`,
  PID 1 이 ping 중. 다음 freeze 시 ~30초 후 자동 reset (4일 다운 →
  30~60초 다운). 영구 설정 박힘 (`/etc/modules-load.d/watchdog.conf`,
  `/etc/systemd/system.conf.d/watchdog.conf`).
  - 함정: X299 PCH 라 처음엔 `iTCO_wdt` 시도했지만, ACPI WDAT 가 PCH
    TCO 리소스를 claim 해서 platform driver 가 silently 무동작. **WDAT
    있는 시스템은 `wdat_wdt` 가 정답.**

## 현재 상태 (snapshot)

### 운영 모드 (2026-08-28 갱신)
- nginx 모드: **OCR × 2** (`nginx.ocr.conf` 활성, `least_conn`, mode chip `2ocr`).
  `OCR_CONCURRENCY=12` (`.env`). `llm` 컨테이너 정지 상태.
- 클라이언트 간 분배: wrapper 0.2.4 `_FairScheduler` — 활성 `client_id` 수로
  12슬롯 분할. 현황은 `/api/services.scheduler`.
- 운영 디렉터리: `/srv/ocrserver/` (jikhanjung 소유, sudo 없이 docker
  compose 가능)
- 운영 컴포즈는 prebuilt image 만 참조

### CPU 상태 (2026-08-28 갱신)
- **코어 4·5 오프라인** — 온라인 CPU `0-3,6-11,14-15` (16→12스레드).
  `offline-bad-cores.service` (enabled, `active (exited)`) 가 부팅마다 적용
  (08-28 03:15 재적용 확인).
  **격리 이후 한 달: MCE 패닉 0건.** 부팅 07-29 04:05 → 08-13 07:54
  (15일, `systemd-shutdown` 정상 종료) → 08-28 03:14 (15일, 정상 종료) →
  현재. 두 재부팅의 사유는 이 세션에서 확인 안 됨 (크래시 아님).
  해제: `sudo systemctl disable --now offline-bad-cores.service`
  ⚠️ 해제하면 프리즈와 세그폴트가 **둘 다** 돌아온다.
- CPU 는 중고 **i7-7820X**, BIOS **F1 / 2017-07-04** (미업데이트, 후순위).
  마이크로코드는 OS 가 `0x2007006` 로드 중 (`intel-microcode` 패키지).

### 컨테이너 / 이미지 (운영서버) — 2026-09-09 01:10 UTC 확인
```
SERVICE      IMAGE                         STATUS
chandra-a    honestjung/ocrserver:0.1.1    Up (healthy, GPU 0, 42.8GB)
chandra-b    honestjung/ocrserver:0.1.1    Exited (0) — 09-08 05:38 의도적 정지, GPU 1 은 현재 비어 있음
nginx        nginx:alpine                  Up (nginx.ocr.conf, resolver + upstream resolve)
wrapper      honestjung/ocrwrapper:0.2.7   Up (WRAPPER_ROLE=ocr, OCR_CONCURRENCY=6, 01:06 재생성)
llmwrapper   honestjung/ocrwrapper:0.2.7   Up (WRAPPER_ROLE=llm; upstream llm 정지라 /llm/* 502)
llm          vllm/vllm-openai:latest       Exited
```
현재 부팅은 **2026-09-08 03:51:58 UTC** 시작 (직전 부팅 정상 종료).
`ocrwrapper:0.2.6`·`0.2.7`·`latest`(=0.2.7) 는 Hub 에 있음. 0.2.1~0.2.5 로컬 태그는
디스크 정리로 삭제. 되돌리려면 compose 태그를 0.2.6 으로 (로컬 보유).
루트 디스크 91% (31GB 여유) — 09-09 정리 후.

### 워크로드 현황 (2026-08-28)
- **OCR: 재개.** PaperMeister 인스턴스 2개(`papermeister-7355a25d`,
  `papermeister-7ceac4ea`)가 동시 사용 중. 누적 7,823건 (done 7,769 /
  done_with_errors 12 / failed 35). 이 동시 사용이 0.2.4의 동기.
- **LLM: 정지** (OCR×2 모드). 필요 시 `sudo /srv/ocrserver/mode-llm.sh`.
- **CPU: Package 47°C** (스로틀 이력 없음). 코어 4·5 가 가장 따뜻.

### RAS / 크래시 포렌식 (2026-07-29 갱신)
- **`/var/crash` 2.1GB** — vmcore 5개(`KDUMP_NUM_DUMPS=5` 상한이라 더 안 늘음)
  + apport `.crash` 8개. 040 의 첫 vmcore `202607270903` 은 **로테이션으로
  이미 밀려났다** (dmesg 는 `.crash` 쪽에 남아 있음).
  현재 보유 vmcore: `202607281901` / `202607290200` / `202607290222` /
  `202607290330` / `202607290404`.
- **⭐ `.crash` 는 0644 라 sudo 없이 읽힌다** (`dmesg.*` 는 0600).
  `VmCoreDmesg: base64` 는 **줄마다 독립 base64 블록** → 줄별 디코드 후
  이어붙여 gunzip. vmcore 가 지워져도 dmesg 는 이쪽에 남는다.
- **rasdaemon**: `active`/`enabled` (07-27 09:16~).
  DB `/var/lib/rasdaemon/ras-mc_event.db` (world-readable).
  **07-29 기준 이틀 관측에도 `mce_record` 0건** — CE 없이 곧바로 치명적
  UC 로 감. CE 축적을 기다리는 전략은 폐기.
  ⚠️ `ras-mc-ctl --errors` 는 `signal_event` 스키마 불일치로 죽음 —
  sqlite3 직접 조회할 것.
- **crash 유틸 설치됨**, **dbgsym 은 발행됐으나 미설치** (2026-08-28 확인:
  현재 커널 7.0.0-30, ddebs Candidate `7.0.0-30.30`).

### DB
- `data/ocrserver.db` — OCR 잡/페이지. wrapper RW. ~1.5GB (jobs 7700+).
- `data/metrics.db` — host metrics. 0.3.14 부터 wrapper 만 연다(수집기는 `POST /internal/metrics`). 전년도는 `metrics_YYYY.db`.
- `data/llmserver.db` — **신규**. llmwrapper RW, wrapper RO. WAL.

### 호스트 보호 / 메트릭
- **하드웨어 watchdog: 활성** — `wdat_wdt`, `/dev/watchdog0`.
  **timeout 300s** (2026-07-27 에 10s → 180s → 300s. kdump 덤프 시간 확보용,
  sysrq 검증에서 100초 필요 확인 후 재상향). systemd 가 절반 주기로 ping.
  - ⚠️ **`bootstatus` 는 이 보드에서 신뢰 불가** — 07-26 리셋 4회 후에도
    계속 `0`. 트립 판정은 `journalctl --list-boots` + 각 부팅 마지막 줄로.
  - **2026-07-23 변경**: 로드 방식이 `/etc/modules-load.d/watchdog.conf`
    → oneshot `wdat-watchdog-load.service` (by-name modprobe, 커널
    denylist 우회). 커널 범프 시 재발 방지. 상세는 devlog 037.
- **kdump: 활성 + 실동작 검증 완료** (2026-07-27 신규, devlog 038).
  `USE_KDUMP=1`, `hardlockup_panic=1`, watchdog 300s 세 개가 **세트로**
  있어야 동작. 덤프 위치 `/var/crash` (`KDUMP_NUM_DUMPS=5`).
  검증: `cat /sys/kernel/kexec_crash_loaded` → **1** 이어야 함
  (`systemctl status kdump-tools` 는 꺼져 있어도 정상처럼 보이니 쓰지 말 것).
  - 실측 소요: panic → vmcore 저장완료 **100초**, 총 다운타임 2분 31초.
    덤프 크기 449M (호스트 RAM 사용 10GB 기준).
  - sysrq 테스트 덤프는 검증 후 삭제함. **`/var/crash` 는 현재 비어 있음**
    (`kdump_lock` / `kexec_cmd` 는 kdump-tools 운영 파일이라 삭제 대상 아님).
    → 앞으로 여기 타임스탬프 디렉터리가 생기면 **실제 프리즈**의 vmcore.
  - 커널 디버그 심볼(dbgsym): **ddebs 에 올라옴 (7.0.0-30.30), 아직 미설치**
    (2026-08-28). 심볼 없이도 dmesg 백트레이스는 심볼화돼 읽힘.
- `ocrserver-metrics.timer` 활성, 1분 주기 → `/srv/ocrserver/data/metrics.db`
- `ocrserver-gpu-power-limit.service` 활성 — 두 RTX 8000 power limit
  230W 를 boot 마다 자동 적용 (025 에서 설치, 이번 reboot 에 첫 자동
  재적용 — 검증 별도 필요)
- wrapper 가 `/srv/ocrserver/docker-compose.yml` RO 마운트해서
  `/api/services._meta.images` 로 노출 (60s TTL)

### Friday freeze 의 잡 잔재
- DB: jobs 4020 (done 4005, done_with_errors 10, failed 5), pages
  113831 (ok 113417, failed 414). processing 0건.
- in-flight 3건 (`4711d32a` Bulat, `6947ccbe` Neuralangelo, `40c6d2a4`
  3DGS) 는 `done_with_errors` 로 reconcile 됨. 사용자가 재업로드 필요.

## 곧 해야 할 작업

**2026-10-23 추가 — 루트 디스크 (devlog 054):**

- 92% → **76%(109 GB 여유)**. Qwen3-14B 를 삭제하고, `hf_cache` 는 `/mnt/disk1/ocrserver/hf_cache` 로 옮겼다(compose 절대 경로).
  `figure_ws` 는 `/mnt/disk1/ocrserver/figure_ws` 로 옮기고 `/srv/ocrserver/figure_ws` 를 심볼릭 링크로 바꿨다(유닛 그대로).
- VG 여유가 0 이라 `lvextend` 는 불가능하다. Docker containerd 저장소가 138 GB 다(content 25 + snapshots 113).
  큰 이미지를 빌드·push 하면 루트가 수십 GB 씩 는다 — 빌드 전에 `df -h /` 를 본다.
- HDD 가 안 붙으면 llm 은 모델을 루트에 다시 받고, 도판 워커는 실패한다. 재부팅 뒤에는 `mountpoint /mnt/disk1` 부터 본다.

**2026-10-23 추가 — pypdfium2 전환 (devlog 050):**

- ✅ 워커 0.3.12 라이브 반영(10-23 02:09 UTC, 사용자 sudo). 10개 모두 0.3.12, 오류 없음. 도판 큐가 비어 있어 실제 항목으로는 아직 안 돌았다 —
  다음 도판 작업의 첫 항목들(페이지 렌더·target·crop)을 확인한다.
- ✅ **OCR 회귀**(10-23 02:56 UTC, chandra-b 0.1.2 + wrapper 0.3.17 pdfium): `kruskal1964.pdf` **15/15, 86 s**(job `b380a32a`, client `claude-verify-pdfium-052`).
  이전 PyMuPDF 세 회(045·046·048)와의 단어 유사도 평균 0.947, 세 회끼리 0.946 — 기준선 안이다.
  5쪽(LaTeX `&` 정렬 위치)·8쪽(배열 도식, 원래 회차 간 0.75–0.80 으로 흔들림)만 조금 낮고 내용 손실은 없다.
- ✅ **chandra 이미지 0.1.2**(10-23, devlog 051): 0.1.1 위 얇은 레이어(`Dockerfile.patch`)로 emSign 대응과 pypdfium2 판 `batch_ocr.py` 를 넣었다.
  Hub push(digest `9fbb4908…`), compose 를 0.1.2 로 바꿨다. ✅ 10-23 chandra-b 로 기동(healthy 8분)·회귀 15/15 확인.

**2026-10-23 추가 — emSign CA 키 유출 (GHSA-6q48-6c7w-9gw2), 도판 작업 재개 전에 처리:**

- 배경: emSign ECC Root CA - G3 아래 중간 CA 키 8개가 유출돼 외부로 나가는 TLS 를 MITM 할 수 있다.
  고친 버전은 certifi ≥ 2026.10.19, pip ≥ 26.2.2(pip 은 내장 certifi 를 쓴다), uv ≥ 0.13.4 다.
- ✅ 10-23 완료:
  - 호스트 OS 저장소에는 G3 가 없다. 시스템 python3 의 certifi 는 OS 저장소를 쓴다.
  - uv(`~/venv/fsis2026` 안의 것이 유일) 0.13.5.
  - 쉬는 venv 9개와 uv cpython 3.10/3.12 는 pip 26.2.2.
  - certifi 가 깔린 venv 4개는 certifi 2026.10.19.
- ✅ 10-23 컨테이너:
  - `wrapper`·`llmwrapper` → `ocrwrapper:0.3.15`: certifi 2026.10.19, pip 26.2.2, ca-certificates 20250419+deb13u1 이라 G3 가 없다.
  - `nginx` → 새 `nginx:alpine`(1.31.8): G3 가 없다.
  - 확인: `/healthz` ok 0.3.15, `/status` 200, 워커 오류 없음. Docker Hub push 완료(digest `afb5973f…`).
- **남은 것**:
  - ✅ `~/venv/ocrserver`(도판 워커 10개가 쓴다): 10-23 pip 26.2.2, certifi 2026.10.19 로 올렸다. 워커는 localhost http 만 써서 재시작은 필요 없다.
  - **정지 이미지** (10-23 확인, 컨테이너를 띄우지 않고 `docker export` 로 봤다). 다시 띄우기 전에 고친다:
    - ✅ chandra: `ocrserver:0.1.2` 로 고쳤다(위 pypdfium2 항목, devlog 051). 옛 uv 는 남아 있지만 런타임에 쓰지 않는다.
    - ✅ llm: `honestjung/vllm-openai:0.20.2-p1`(10-23, devlog 052). 같은 vLLM 0.20.2 에 보안 레이어만 얹었고, Hub 새 저장소(digest `2b525d22…`)에 올리고 compose 를 바꿨다.
      **LLM 모드 복구 때 Qwen3-32B-AWQ 기동을 확인한다** — 문제가 생기면 `vllm/vllm-openai:latest` 로 되돌린다.
    - `dolfinserver2:0.29.6`(안 씀): pip 25.0.1, G3 있음. `figsplit-review`(실행 중)는 정상이다.
  - ✅ `figsplit/model/.venv`: 10-23 pip 26.2.2(사용자 요청, 학습 중이었지만 학습은 pip 을 쓰지 않는다). certifi 는 이미 2026.10.19 였다. **이로써 이 호스트의 emSign 대응은 끝났다.**

**2026-10-20 추가:**

- **한도 75% 전환**: 동시 10 으로 시간당 ~3–4.5%라 10-21 이른 시간(UTC)에 75% 에 닿을 것으로 예상한다(09:26 에 8%).
  70%를 넘으면 5분 간격 감시(scratchpad `watch50.sh` 방식)를 띄워 넘치지 않게 전환한다. 세션 cron(ee0f1181)은 10-27 에 만료된다.
- **link 느린 모드 한계**: S=3600 에서도 시간당 ~$4 다. 더 낮추려면 둘 중 하나다(사용자 결정 대기).
  (a) `sudo systemctl stop ocrserver-figures-worker@{2..10}` (사용자 실행), (b) wrapper 에 전체(워커 공통) 간격을 추가한다.
- **10-20 18:07 백업 확인**: 컨테이너 실행(`backup_db.sh`)·WAL 첫 회. `backup.log` 에 `backup OK` 와 그 시각 워커 500 이 없는지 본다.
- **WAL 파일 크기**: 배포 직후 `ocrserver.db-wal` 260 MB(시작 때 cleanup 이 workspace 행 2,647개를 지운 큰 트랜잭션). 체크포인트 뒤에도 파일은 줄지 않고 재사용된다 — 계속 커지면 확인.
- **호스트 DB 접근 제거 마무리** (규칙은 위 박스):
  - ✅ `backup_db.py`·`backup_db.sh` 라이브 반영(사용자 sudo cp), crontab 을 `backup_db.sh` 로 교체(10-20 07:50).
  - ✅ figsplit: 라이브 DB 를 열지 않게 바꿨다(figsplit `9b60a6d`, 10-20). `ocrserver_ro()` 는 라이브 경로를 거부하고,
    `snapshot.py` 는 최신 일일 백업만 읽어 자기 `snapshots/` 에 gzip JSONL 로 복사한다(`--live` 제거).
  - ✅ `metrics.db`: 수집기는 호스트에서 모아 `POST /internal/metrics` 로 보내고 DB 는 wrapper 만 연다(0.3.14, 방식 A 사용자 결정).
    유닛 `ocrserver-metrics.service` 는 `--db` 제거·`User=jikhanjung`. 라이브 반영은 사용자 sudo cp + daemon-reload.
  - `backfill_hashes.py` 는 일회성 도구(기본 `--db /data/...`, 컨테이너 경로)라 호스트에서 돌리지 않으면 된다.
- **OCR+LLM 복구**: figsplit 학습이 끝나고 사용자가 요청하면 `mode-llm.sh`(chandra-a + llm)로 복구하고 OCR 회귀 `kruskal1964.pdf` 15/15 를 확인한다.


**2026-10-06 추가:**

- 첫 자동 백업(10-06 18:07 UTC) 확인: `/mnt/disk1/backups/ocrserver/backup.log` 에 `backup OK … 원본 잠금 N s`. 잠금이 5 s 에 가까워지면
  (DB 가 커지면) wrapper 쓰기가 실패할 수 있다 — 그때는 ocrserver.db 를 WAL 로 바꾸는 wrapper 변경(llmserver.db 처럼)을 검토.
- `/healthz` 는 이제 클라이언트·스모크의 배포 확인 기준. 배포 때 `wrapper/version.py` 를 빼먹지 말 것.
- link 실패 10건(옛 형식 시절 stall)은 여전히 재제출 안 됨 — 구간 형식으로 다시 내면 통과할 가능성이 높다(PaperMeister 에 전달).

**2026-09-30 추가:**

- 구간 형식(P03) link 첫 완료분 확인: `/figures` 요약의 항목 수가 0 이 아닌지(0.3.9), 시간·출력이 A/B 수치(출력 55–65%)와 맞는지,
  stall 이 줄었는지. `figure_ws/<hash>/<digest>/items/<id>/run/aN/` 의 `response.json` 에 `segs`.
- `seg_format_proposed.md` 의 `d=` 남용 방지 한 줄은 A/B 에서 시험하지 않았다 — PaperMeister 가 쓴 지시문에 들어갔는지, `d=` 빈도(러시아어
  а/б 하위 항목 도판)를 운영 답에서 확인.
- 워커 fatal 판정: 이제 한도는 codex 오류 이벤트로만 잡힌다. 실제 사용량 한도가 오면 제대로 멈추는지(두 워커 동시 정지) 첫 사례에서 확인.

**2026-09-29 추가:**

- 워커 2개 첫 며칠: 24 h 호출 수·ok 비율·stall 빈도가 1개 때(529/529)와 비교해 어떤지, codex 사용량 한도 경고가 오는지. 한도에 걸리면
  두 워커가 함께 멈춘다 → 원인 해결 후 `POST /figures/worker/resume`. 필요하면 `@2` 만 끄면 된다.
- PaperMeister 에 전할 것: link failed 10건 중 같은 크기 재제출로 다시 실패한 `79fa0b44`·`e0837de8` — 더 잘게(플레이트 1장 단위까지).

**2026-09-23 추가:**

- ✅ (09-29 워커 2개로 결정·적용, devlog 048) ~~검토사항: 도판 워커 동시 처리 수 (지금 1건)~~. 파이프라인 조절은 거의 전부 클라이언트(PaperMeister: 무게 분할·reading set·
  큐 채우기·검증) 몫이라, 서버에 남은 처리량 지렛대는 사실상 이것 하나(간격 60 s 는 link 에서 전체의 ~5%). 결정 보류 이유: **codex 구독
  토큰 한도와 맞물림** — 동시 2건이면 시간당 토큰 소모도 대략 2배. 참고 수치: 24 h 275호출 무사고(09-21~22, 60 s 간격, panels 위주),
  link 는 항목당 입력 수십만·출력 ~10–40k 토큰. 판단 재료가 필요하면 한도 경고/차단 시점의 시간당 토큰량을 먼저 확인.
- PaperMeister `figure_queue.py` 무인 큐(기본 `--max-queue 120` "≈12 h", `--max-pages 200`)가 며칠씩 서버를 채운다. 120 ≈ 12 h 는
  항목당 6분 가정 — link 실측은 13–18분이라 30 h+. 무인 장기 실행이 기본이 되므로 docker 자동 업그레이드 제외 결정의 비중이 커짐.
- reading set(PaperMeister devlog 113)으로 논문당 작업 폴더가 여러 개 생긴다 — `figure_ws` 1.9 GB·81폴더(09-23), 루트 80%. 7일 TTL 로 정리되는지 관찰.
- fsis2026 이 PaperMeister 도판 가이드를 "fsis 용으로 재작성 예정" 으로 복사(`42e559a`) — fsis 가 `/figures` 클라이언트가 되면 도판 큐에도
  client 간 공평 분배가 필요해질 수 있음.

**2026-09-16 추가:**

- ~~PaperMeister 진행 대조 / 워커 유닛 설치~~ → 둘 다 끝. G 까지 수령(명세 v2·프롬프트 3벌, 계약 테스트 27 checks), 유닛 가동 중.
- ✅ **첫 실제 호출 (09-17 00:20 UTC)**: link 30편 큐. 첫 편 46쪽 968 s·24/24·항목 223 (devlog 047). → link 상한 **3600 s**,
  heartbeat **4200 s** 로 올림(`.env`, compose). 큐는 편당 5분 간격 + 세션이라 **몇 시간** 돈다 — `/status` 카드·`GET /api/figures`
  로 진행 확인. `budget_exhausted` 가 나오면 그 편의 쪽수·`run/aN/events.jsonl` 을 보고 상한 또는 지시문 조정.
- ✅ **워커 수정본 설치됨 (08:09 UTC)** — 재연결 알림 오판·stall 감시(`FIGURES_IDLE_TIMEOUT` 900 s)·재시작 시 간격 유지.
  stall 로 상한 초과됐던 잡 `62e3bf3b` 는 resume 되어 2차 시도 중. 다음 재시작부터는 `figure_ws/.next_call_at` 로 간격이 유지된다.
- **큰 논문은 클라이언트가 분할** (PaperMeister `672de8a`): 도판 40개 초과면 `figures[]` 를 쪽 순서로 나눠 같은 잡의 항목 여럿으로
  (`…#i/n`, `part`). 109쪽·도판 91 논문(`a95486d6`) 은 3차도 3600 s 상한(재연결 6회) → 클라이언트가 3항목으로 재제출 예정.
  291쪽·도판 121 잡 `2385bb6a` 는 요청대로 **cancel** 했다(0.3.5 신설). 218쪽·도판 65 잡 `3829611f` 는 취소 요청이 오기 전
  10:52–11:52 에 이미 돌아 3600 s 상한(재연결 6회, `budget_exhausted`) — 둘 다 분할 재제출 대상.
- ✅ (0.3.6 에서 고침) 소소한 표시 버그: 워커가 `sleeping`(300 s) 중이면 `/api/figures` 의 `alive` 가 false 로 보인다(last_seen 180 s 기준). 다음 wrapper 수정 때
  기준을 `max(180, MIN_INTERVAL+60)` 로.
- **워커 스크립트 라이브 갱신 대기 (sudo cp, 급하지 않음)**: 13:26 커밋 — idle 감시가 `error`(재연결) 이벤트만 오는 구간을 진행으로
  안 센다. 지금 라이브(12:12 설치본)는 재연결 루프에 빠진 세션이 3600 s 하드 상한까지 간다(그 전엔 60분 → 30분 차이).
- **idle 감시 1800 s** (09:47, `.env` + 코드 기본값): 900 s 는 긴 논문의 최종 JSON 생성 구간을 stall 로 오판했다(devlog 047).
  109쪽·도판 91 논문 `a95486d6` 이 3차(마지막) 시도 중 — 또 실패하면 `POST /figures/link/<job>/resume?retry_errors=true`.
- **09-18 03:30 UTC docker 자동 업그레이드 (docker-ce 29.8.0→29.8.1) 로 전 컨테이너 재시작** — 재부팅 아님. `restart: unless-stopped`
  로 자동 복구, chandra-a·llm 모델 재로딩 ~3분 동안 OCR/LLM 502. 도판 워커는 항목 사이 대기 중이라 손실 0(figure 큐 그대로).
  같은 사고 3번째(memory: unattended_upgrades_docker) — docker 패키지를 unattended-upgrades 에서 제외할지 결정 필요
  (`/etc/apt/apt.conf.d/50unattended-upgrades` 의 `Package-Blacklist` 에 `docker-ce`·`docker-ce-cli`·`containerd.io`).
- **큐 페이지**: `http://<host>:8080/figures` — 워커 상태·진행/대기·편당 평균·남은 시간·항목 표(30 s 갱신). `/status` 카드에서 링크.
- ✅ **link 큐 완주 (18:49 UTC)**: PaperMeister 27편 → done 항목 36, 도판 요청 707 → 답 542, 항목 3,898, skipped 165.
  세션 합 7.4 h, 입력 12.6M 토큰(대부분 캐시), 출력 546k. 실패 0. `budget_exhausted` 3 중 2 는 분할 전 단일 항목(218쪽·109쪽,
  분할판이 완주해 대체됨), **남은 구멍 하나: 291쪽 논문(7450) 1/4(도판 40)** — 두 번 다 재연결 뒤 3600 s 상한. 같은 논문의
  2/4·3/4(각 40) 는 21·27분에 40/40 완료. 시도 2 라 `resume` 한 번 남았지만, 이 묶음만 두 번 막힌 걸 보면 클라이언트가 20개씩
  둘로 다시 내는 편이 낫다. 큐 페이지: `/figures`. → 클라이언트가 2×20 으로 재제출(09-18 01:32, 잡 `a68bc58f`) → **둘 다 완료**
  (19/20 항목 92 · 20/20 항목 171). **27편 link 전부 끝남** (02:15 UTC). 워커 재시작 후 detect 상한 1200 s 적용됨, 간격 유지 동작 확인.
- **PaperMeister 1차 거둠 평가 (09-18)**: 게이트 자동 신호 통과 — 반영 397 + 형제 복사 23, 거절 0, `description_not_printed` 0.
  검수 사유 대부분은 검사기 과민(키릴 오독 교정) 또는 detect 몫(파서가 사진별로 나눈 한 그림 → detect 트리거에 추가). 다음은
  **detect 표본 10건**(`detect_figures.py --limit 10`) — 서버의 첫 실제 detect. 대비해 `.env` `FIGURES_SESSION_TIMEOUT_DETECT=1200`
  (기본 600). 워커 재시작(idle 창)으로 적용.
- ✅ **③ panels 112장 완주 (09-18 09:15–17:20 UTC, 간격 120 s)**: 3편(Westergård 15 · 291쪽 68 · 109쪽 29), **112/112 done**,
  평균 107 s, 끊김 0, 전부 compound, **패널 1,426 vs 항목 1,429**. 클라이언트 프롬프트(`panels.md`) 그대로. 다음은 PaperMeister
  `split_panels.py --collect --execute`.
- **link 무게 기준 재제출 (`48e7047`) 결과**: Barrande 231쪽 6묶음 중 **5 done**(플레이트 10장씩 19–23분, 항목 277–484), 1/6(플레이트 15)
  은 stall 로 3회 소진 `failed`(잡 참고: 아래) — 무게 80 도 이 논문의 앞쪽 플레이트엔 크다 → 그 묶음만 `--per-item 40` 으로 재제출
  (클라이언트 계획대로). McNamara 289쪽 2묶음 done(66 도판 → 57, skipped 9 · 13 → 11). 워커 idle 감시가 이번엔 30분에 끊어
  60분 낭비는 없었다.
- **웹소켓 끊김 = 긴 답 생성 구간에서 서버가 닫는 것, 망 문제 아님** (09-18 분석, devlog 047 · memory). HTTPS(SSE) 전송 실험은
  덜 끊기나 40 도판 항목에서 역시 3회 끊김·타임아웃 → **워커 전송 그대로**. 해법은 클라이언트의 답 크기 분할(PaperMeister `48e7047`,
  무게 기준). 231쪽 두 묶음·291쪽 1/4 의 `budget_exhausted` 는 그 분할판 재제출로 대체. 서버 resume 하지 말 것.
- **09-18 06:00 배치**: link 재연결 9항목(detect 로 병합된 도판, ①′→②) + **첫 실제 ③ panels 111항목**(3편, 클라이언트 `panels.md`).
  간격이 지배해(111 × 5분 ≈ 12 h) 사용자 결정으로 **`FIGURES_MIN_INTERVAL=120`** (06:02, `.env` + wrapper 재생성; 워커는 claim
  응답에서 읽으므로 재시작 불필요). 이틀간 100+ 호출에 한도·로그인 문제 0. panels 첫 결과가 오면 클라이언트 프롬프트로
  `bbox_figure_1000`·`annotation_indices`·`non_compound_reason` 이 오는지, 세션 시간을 본다.
- ✅ **detect 표본 완주 (09-18 02:26–05:37 UTC)**: 10편 27항목(쪽 단위) **27/27 done**, 실패·상한 0, 재연결 1건. 세션 72–454 s
  평균 135 s(상한 1200 의 11%), 입력 1.6M 토큰. 힌트 상자 128 → 도판 29, dismiss 6. 유형별: OCR 이 못 잡은 플레이트 쪽 생성
  (`plate_without_pictures` → Pl. 50), 사진 26·20·19·20장 플레이트 쪽 4개를 각각 하나로 병합(`图版 I` 등, 설명 쪽 찾음),
  조각 19개 → 도판 10개(`caption_shared`), `dup_number` 는 펼침 스캔 중복 확인, 설명 글·장식 6건 dismiss. `from`/`dismiss`/
  `pages_consulted` 전부 스키마대로. 서버 쪽에서 detect 는 link 보다 빠르고 안정적 — 다음은 클라이언트 반영(merge 등 verdict 도출)
  과 병합된 도판의 link 재실행, 그리고 ③ panels.
- **분할 결과 (40개 묶음)**: 218쪽 38/40+25/25 · 109쪽 39/40+39/40+11/11 · 291쪽 40/40+40/40+1/1. 40개는 망이 버티면 충분하고,
  skipped 도 묶음당 0–2 로 단일 항목 시절(31·44·49)보다 훨씬 낫다. 세션 13–29분.
- ~~PaperMeister 에 전달: 같은 논문 3중 제출~~ → 클라이언트가 고침(`acacde5`: Zotero 부모 셋에 걸린 PDF 라 PaperFile 행 셋 → 해시당 1회 제출 + 형제 행에 전파). 서버 dedup 은 그대로.
- **워커 스크립트 갱신 절차**: dev 트리 수정 → `sudo cp scripts/figures_worker.py /srv/ocrserver/scripts/` → 재시작. 재시작은
  sudo 없이도 됨: `kill -TERM $(systemctl show ocrserver-figures-worker -p MainPID --value)` → release + systemd 가 30 s 안에 재기동.
  `.env` 변경도 같은 방법. 유닛 파일이 바뀌면 `sudo systemctl daemon-reload`. 큐가 돌 때는 `/status` 가 "간격 대기(sleeping)" 일 때.
- ~~워커 재시작 규칙~~ → 0.3.3 부터 SIGTERM 시 항목을 즉시 release (시도 환불). 아무 때나 재시작해도 된다.
- ✅ **PaperMeister G 완료 (09-16 밤, PaperMeister `a77bd64`)** — `docs/figure_server_spec_v2.md`(항목 내용·응답 스키마, **wrapper 0.3.2 전송 형식에 맞춤**: `items[].key` · link는 논문당 항목 하나 · detect 항목은
  `page`+`hint_boxes`+`figure_keys` 옆에 모델용 `figures[]`·`reasons`·`hints`) + `papermeister/figure_prompts/`(detect·link·panels `.md`+`.schema.json`, 요청에 실려 오므로 복사 불필요;
  스키마는 required 전부·additionalProperties false) + `scripts/link_figures.py --dump`·`split_panels.py --dump`의 실제 요청 JSON(테스트 픽스처 후보).
  **다음은 PaperMeister H**(HTTP 클라이언트·레인의 제출/폴링/반영·detect 반영) — 서버 쪽은 첫 실제 호출을 함께 지켜보는 것.
  ✅ 서버 쪽 대조 (같은 밤): `wrapper/tests/contract_spec_v2.py` 가 그 프롬프트·스키마 실물로 명세 §4–§6 요청·응답을 통과 (27 checks). 서버·워커 변경 불필요.
  ✅ panels 파일럿 6장(라이브 코퍼스, fsis 프롬프트) 6/6 done, 70–88 s/장 — devlog 047 표. 서버·워커는 실사용 준비 끝.

**2026-09-14 추가:**

- **GPU 1 공유 첫 실사용 관찰**: FigEx 나 dolfinserver2 학습을 실제로 llm 과
  같이 돌려 보고 LLM 응답 지연이 거슬리는지 본다. 거슬리면 MPS 검토
  (`nvidia-cuda-mps-control -d`) 또는 긴 학습은 밤에. detect 학습(17h) 은
  `LLM_GPU_UTIL=0.45` 로 내리고 llm 재기동 후 시작.

**2026-09-09 추가:**

- ~~**PaperMeister** 잡 `7f775429` 재제출~~ → **완료** (01:26 UTC `e610f7e2` 6/6 done).
- ~~**hf_cache 정리 (Qwen3.5 52GB)**~~ → **완료** (01:12 UTC, `/mnt/disk1/hf_cache_unused/`).
  남은 후보: `models--Qwen--Qwen3-14B` (28GB, 옛 LLM 모델 — compose 는 32B-AWQ 를 씀).
  확실히 안 쓰면 같은 방식으로 `sudo mv`.
- **`~/backups` 를 disk1 로 심링크** (sudo 불필요, 사용자가 실행): 백업은
  kopri_desktop 이 매일 19:04 UTC 에 scp 로 밀어넣는다 (sshd 로그 확인). 데스크톱
  쪽 스크립트를 안 건드리고 서버에서 경로만 돌리는 방법:
  ```bash
  mv -n ~/backups/*.db.gz /mnt/disk1/backups/papermeister/ && rmdir ~/backups \
    && ln -s /mnt/disk1/backups/papermeister ~/backups && ls -la ~/backups/
  ```
  다음날 19:05 UTC 이후 `ls -la ~/backups/` 로 새 파일이 disk1 에 떨어졌는지 확인.
- ~~**OCR×2 복귀**~~ → **완료** (01:33 UTC `docker compose up -d chandra-b`, 아래 모드 참고).

**2026-08-28 추가:**

0. ~~**LLM 모드 실검증**~~ → **완료 2026-09-14** (devlog 045). 아래는 기록용.
   `sudo /srv/ocrserver/mode-llm.sh` 후 `curl http://localhost:8080/llm/health`
   (200), `/llm/v1/chat/completions` 짧은 요청 1건, `/status`의 LLM 카드.
   확인 대상은 resolver 전환된 `nginx.llm.conf`의 `/llm/` `rewrite` 경로
   (문법 검증만 된 상태). 실패 시 `git show 5af2266 -- nginx.llm.conf`.


**(2026-07-30 시점 목록 — 코어 격리 판정은 통과했으므로 1번은 완료)**

devlog 041 로 우선순위를 다시 조정했다. **문제는 하나 — 열화된 CPU 코어.**
지금은 "코어 5 국소 결함인가" vs "다이 전체로 번지는가" 의 구분 단계이고,
격리 실험이 그 답을 공짜로 준다. **BIOS 는 그 뒤로 밀었다.**

1. **코어 격리 24h 판정 (코드 작업 없음)** — **12h 는 통과했다** (§방금 한
   작업 ②). 남은 것은 **2026-07-30 06:58 UTC (15:58 KST)** 의 24h 지점.
   ```bash
   uptime; journalctl --list-boots --no-pager | tail -5
   ls -la /var/crash/; cat /sys/devices/system/cpu/online
   docker inspect ocrserver-llm-1 --format '{{.RestartCount}} {{.State.StartedAt}}'
   ```
   - 유지되면 devlog 041 §8 에 확정 한 줄 추가하고 이 항목 종결.
   - 새 `/var/crash/2026*` 디렉터리가 생기면 즉시 에러 CPU 확인:
     **4/5/12/13 이 아닌 CPU 면 → 다이 전체 열화 → 2번으로 직행.**
   - `.crash` 가 아직 없으면 `sudo grep -h 'Hardware Error' /var/crash/2026*/dmesg.*`
2. **CPU 교체** — 격리가 안 먹거나 다른 코어에서 재발하면 **유일한 답.**
   LGA2066 소켓. 중고 아닌 물건이거나, 이 워크로드(24/7 vLLM)에 맞는
   다른 구성으로 갈지 판단.
3. **⭐ BIOS F1 → 최신 업데이트 — 계획서 작성 완료, 사용자가 실행 예정**
   → **`devlog/20260730_P01_bios_f1_to_latest_plan.md`** (준비물·절차·검증 15항목).
   - **목적은 오직 "미래의 CPU 교체 경로 확보"** — 죽은 CPU 로는 BIOS 를
     못 올리고, 신형 CPU 를 꽂아도 구 BIOS 가 인식 못 해 부팅 불가가 된다.
     **MCE 치료는 기대하지 않는다** (마이크로코드는 이미 OS 가 `0x2007006`
     로드 중, 한 코어 편중은 전압보다 실리콘 열화 그림).
   - **선행 조건: 24h 판정 통과 후에 실행** — 전에 하면 코어 격리 실험
     결과가 오염된다.
   - 플래시 자체 위험은 낮다: **Q-Flash 는 CPU 0 단독 실행이라 결함 코어 5 가
     명령어를 인출하지 않는다.** 컨테이너도 재부팅으로 자동 정지.
   - ⚠️ 놓치기 쉬운 것: BIOS 리셋으로 **Above 4G Decoding** 이 꺼지면 GPU
     2장 초기화 실패 가능 → **진입 전 설정 화면 전부 촬영**.
   - 사후 검증은 P01 §7 (037 watchdog / 038 kdump 함정 포함 15항목).
   - 성공 시 Cascade Lake-X 까지 열려 **i9-10900X** 가 9900X 보다 나은
     후보가 된다 (P01 §9).
4. **완화책 (원인 규명 아님, 급하면)** — `--enforce-eager` 를 빼거나
   14B fp16 으로 롤백하면 호스트 CPU 명령어량이 줄어 크래시 빈도는
   내려갈 것으로 예상. **결함 CPU 를 덮는 것뿐이라는 점을 명확히 할 것.**

### 종결된 항목 (devlog 041)

- ~~**CE 스트림 관측**~~ → **종결.** rasdaemon 이틀 관측에도 `mce_record`
  0건. CE 없이 곧바로 UC 로 가는 유형이라 기다려도 안 쌓인다.
- ~~**2회차 vmcore 로 Bank 0 IFU 확인**~~ → **완료.** 12건 전수가 동일
  시그니처. 재검토 조건 없음.

### 취소된 항목 (devlog 040 §6)

- ~~**Marlin 커널 배제 테스트** (`--quantization awq`)~~ → **취소.**
  설정이 40여 회 재시작 내내 불변인데 크래시율이 07-25 부터 9배로 뛰었다.
  정적 커널 버그로는 설명 불가. 실행하지 말 것.
- ~~**14B fp16 롤백 (판별 목적)**~~ → 위 5번으로 강등 (완화책일 뿐).
- ~~**GPU 스왑** (`device_ids` 1→0)~~ → 취소. MCE 는 CPU 소켓 0 사건이고
  GPU 와 무관.
- ~~**DIMM 재장착 / 슬롯 교체**~~ → 취소. `ADDRV=0` 으로 DRAM 배제.
  단 `CPU1_DIMM_C0` 미인식 자체는 BIOS 업데이트 후 재확인 가치 있음
  (메모리 트레이닝 개선으로 4장 다 잡힐 수 있음 — 성능 이슈지 안정성 아님).

### 그 외 (우선순위 낮음)

6. **dbgsym 설치** — 2026-08-28 확인: 현재 커널 7.0.0-30 의 심볼이 ddebs 에
   **발행됨** (`Candidate: 7.0.0-30.30`), 아직 설치 안 함.
   `sudo apt install linux-image-7.0.0-30-generic-dbgsym` (~1GB, 루트 여유
   확인). MCE 가 한 달째 0건이라 급하지 않음 — vmcore 가 새로 생기거나
   커널이 범프되면 그때 버전 맞춰 설치. `crash` 유틸은 설치돼 있음.
7. **호스트 메모리 테스트** — 우선순위 대폭 하향 (DRAM 배제됨).
   그래도 완전 무죄는 아니므로 케이스 열 일 있으면 memtest86+ 수 시간.
8. **GPU ECC 활성화 검토** — 가용 VRAM 1~2% 감소로 현재 44.5GB 쓰는 모델이
   빠듯해질 수 있어 켠 뒤 로딩 확인 필요. GPU 리셋(리부팅) 동반.

### C. 기타

11. **docker 로그 크기 제한은 보류** — `daemon.json` 에 `max-size` 가 없어
    무한 증가하는 건 맞지만(llm 37.6MB/33일), 지금 켜면 **오래된 크래시
    로그가 실제로 지워짐**. 조사 끝난 뒤에 설정할 것.
5. 잔재 정리 (미관/혼동 방지): 부팅 시 `wdat_wdt is deny-listed` 경고
   (037 에서 대체된 옛 modules-load.d 잔재), `wdat-watchdog-load.service`
   의 `Documentation=` 이 URL 이 아니라 부팅마다 `Invalid URL` 3줄.
6. **디스크**: 루트 83% 사용 (271G/344G, 59G 여유). `hf_cache` 에 테스트로
   받은 Qwen3.5-35B-A3B(~18GB)/27B 메타데이터가 정리 후보 (devlog 033).

기존 백로그는 [TODOs.md](TODOs.md) (mode 스크립트의 nginx reload,
lifespan resume sync read, 잡 fair 스케줄링, fitz.open 중복 등).

## 참고 위치

- 데브로그: `devlog/20260520_013_*.md` ~
  `20260729_041_mce_localized_to_core5_and_cpu_offlining.md`
  - 파일명 규칙: `YYYYMMDD_<NNN>_*.md` = **사후 기록**,
    `YYYYMMDD_P<NN>_*.md` = **계획서** (2026-07-30 신설).
    현재 계획서: `20260730_P01_bios_f1_to_latest_plan.md`
- 메모리(자동 컨텍스트): `~/.claude/projects/-home-jikhanjung-projects-ocrserver/memory/`
  - `reference_watchdog_setup.md` (2026-07-27 정정: timeout 180s 변경 가능,
    bootstatus 신뢰 불가)
  - `reference_kdump_setup.md` (신규 — kdump 3-고리 구조 + 한계)
- 메트릭 스크립트: `scripts/metrics_collector.py`, `scripts/systemd/`
- 운영 명령:
  ```bash
  # 모드 전환 (호스트 직접)
  /srv/ocrserver/mode-ocr.sh   # 2 GPU OCR
  /srv/ocrserver/mode-llm.sh   # 1 GPU OCR + 1 GPU LLM
  # 모드 전환 (웹): /status 의 → OCR / → LLM 버튼
  # 로그
  docker compose -f /srv/ocrserver/docker-compose.yml logs -f wrapper
  # DB 인스펙트 (sudo 없이)
  docker exec ocrserver-wrapper-1 python3 -c "import sqlite3; ..." # /data/*.db
  # watchdog 상태 (sudo 없이)
  systemctl show | grep -i watchdog
  cat /sys/class/watchdog/watchdog0/state
  # ⚠️ bootstatus 는 이 보드에서 신뢰 불가 (리셋 후에도 계속 0). 아래를 쓸 것:
  uptime; journalctl --list-boots --no-pager | tail -10
  # 크래시 원인 (sudo 없이): /var/crash/*.crash 의 VmCoreDmesg 디코드
  ls -la /var/crash/
  # CPU 격리 상태
  cat /sys/devices/system/cpu/online   # 정상값 0-3,6-11,14-15
  ```

---

_세션 전반 (프리즈 → kdump) — 상태 점검 중 07-26 호스트 프리즈 4회 발견(watchdog 이 매번 자동 복구해서 은폐돼 있었음). 죽을 때 로그는 4번 다 무증상(panic/Xid/MCE 전무). 원인 규명이 막힌 근본 이유가 vmcore 체인 3군데 단절(`USE_KDUMP=0` + `hardlockup_panic=0` + watchdog 10s < 락업 판정 20s)임을 확인하고 셋 다 수정. **sysrq 강제 panic 으로 end-to-end 검증 통과 — vmcore 449M 확보, 총 다운타임 2분 31초.** 검증 중 마진 부족(캡처커널 부팅 71초 + 덤프 29초 = 100초 vs watchdog 잔여 90~180초)이 드러나 watchdog 을 300s 로 재상향. 커널 범프 내성 확인(037 함정 해당 없음). watchdog 메모리 2건 정정(timeout 변경 가능, bootstatus 신뢰 불가). devlog 038. **근본 원인은 여전히 미상 — 다음 프리즈의 vmcore 가 관건.** 남은 것은 dbgsym(ddebs 에 7.0.0-28 미발행, 저장소만 등록)._

_세션 후반 (EngineCore 세그폴트) — 038 의 EngineCore 크래시를 devlog 039 로 마저 추적. **원본 로그를 직접 읽어보니 038 의 "로그 유실" 은 오진**이었고(로테이션 없음, `docker logs` CLI 가 부분만 반환), 실제로는 **SIGSEGV 10건**이 온전히 남아 있었음. 충돌 지점이 10건 모두 무관 → **메모리 손상 시그니처**. 이어서 "하드웨어는 보드/CPU 교체 이후 계속 동일" 이라는 전제를 반영해 **작업량으로 정규화**하니 결론이 바뀜: 32B-AWQ 는 토큰당·가동시간당으로도 **약 6배** 더 자주 죽고, 정작 **호스트 RAM 은 16.1GB→10.3GB 로 덜 씀** → 호스트 RAM 불량 가설 반증, **AWQ/Marlin 커널이 유력**. 프리즈와 세그폴트는 **별개 문제로 분리**(프리즈는 두 모델 시대 모두, 세그폴트는 32B 시대만). 내일 첫 작업은 GPU 스왑이 아니라 **`--quantization awq` 로 Marlin 배제 테스트**._

_세션 종료: 2026-07-27 — 프리즈(038)와 세그폴트(039) 두 라인을 분리해 정리하고 마감. **프리즈 쪽은 kdump 3-고리 복구 + sysrq 실동작 검증까지 완료**(watchdog 300s), 이제 다음 프리즈의 vmcore 만 기다리면 됨. **세그폴트 쪽은 SIGSEGV 확인 + 작업량 정규화로 AWQ/Marlin 커널을 1순위 용의자로 좁힘**. 오늘 내 오진 2건(로그 유실 / 호스트 RAM 주범)은 devlog 038·039 에 정정 표시로 남김. 커밋 6개, devlog 2편, 메모리 4건. 마감 시점 상태: 컨테이너 5개 정상, git clean, `/var/crash` 비어 있음(테스트분 삭제), PaperMeister 재개돼 GPU1 가동 중, 05:06 재부팅 이후 요청 142건·EngineCore 500 0건. **내일 첫 작업은 `--quantization awq` 로 Marlin 배제 테스트** — 적용 후 기동 로그의 `quantization=` 값이 실제로 바뀌었는지 확인하는 것이 실험 성립 조건._

_2026-07-30 00:05 (격리 17h 결과 — 실험 성공) — **두 증상이 동시에 멈췄다.** 호스트 MCE 패닉 0건(기대 4.5, 우연 1.1%)에 uptime 20h 로 MCE 시대 최장(이전 10h47m), 그리고 **설계 시 기대하지 않았던 LLM HTTP 500 도 1,441 요청에 0건**(기대 6.5, 0.15%) — 마지막 500 이 격리보다 2.5h 앞선 07-29 04:22:50 이고 이후 엔진 연속 가동 19h43m, `RestartCount` 불변. 그 사이 부하는 요청 ~100/h·생성 ~81k tok/h·GPU1 95~100% 로 크래시 구간과 동일했다(단 07:00~10:45 3h47m 공백은 할인해야 함). → **040 의 "하나의 열화 CPU 가 프리즈와 세그폴트를 모두 낸다" 가 실험으로 확인되고 위치가 코어 5 로 특정됨. 039 의 AWQ/Marlin 가설 완전 종결.** 다만 이건 "코어 5 결함" 만 증명하고 "다이 전체로 번지는가" 는 답하지 않으므로 **CPU 교체 계획은 유효** — 얻은 것은 12스레드 안정 운영으로 준비할 **시간**이다. devlog 041 §8~10. **남은 판정은 24h = 07-30 06:58 UTC (15:58 KST)**, 이후 관찰 포인트는 **4/5/12/13 이 아닌 CPU 번호로 MCE 가 뜨는지** 하나뿐._

_2026-07-29 (코어 국소화 → 격리 실험) — 사용자의 "오늘은 오래 잘 돌고 있네" 로 시작했으나 실제로는 **uptime 2시간, 마지막 크래시 2시간 전**이었고 040 이후 이틀간 **12번 더 죽어 있었다**(MTBF 3.8h). watchdog+kdump 복구가 2분이라 서비스가 멀쩡해 보인 것 — 038 의 은폐 구조 반복. **apport `.crash` 가 0644 라 sudo 없이 읽힌다**는 걸 발견해(줄별 base64 → gunzip) **MCE 12건을 전수 디코드**했고, 전부 동일 `Bank 0 / 0x0005 / PCC=1` 인 데 더해 **에러 CPU 가 10건 CPU 5, 2건 CPU 4, 나머지 6개 코어는 0건** — 결함이 **물리 코어 5 하나**에 국소화됨을 확인. 1건은 커널 `intel_idle_ibrs` 에서 터져 **부하/발열 가설도 폐기**. rasdaemon 은 이틀간 CE 0건이라 CE 관측 전략 종결. → **BIOS 를 후순위로 내리고**(마이크로코드는 이미 OS 가 `0x2007006` 로드 중, 중고 보드 벽돌 리스크 회피) 리스크 0 인 **코어 4·5 오프라인**을 먼저 적용. `chcpu` 가 재부팅에 안 남는데 이 박스는 3.8h 마다 리셋되므로 **영속화가 실험 성립 조건** — `offline-bad-cores.service` 로 고정. devlog 041. **다음 작업은 코드가 아니라 판정: 06:58:33 UTC 기준 12h 무크래시=유의미(4%), 24h=확정(0.1%). 다른 코어에서 재발하면 다이 전체 열화 → CPU 교체 즉시 착수.**_

_2026-07-27 오전 (첫 vmcore → 원인 확정) — 038 에서 고쳐 둔 kdump 가 **설치 당일 09:02 프리즈를 그대로 캡처**. 사인은 **Fatal Machine Check Exception, Bank 0 (IFU), internal parity error, PCC=1** — `ADDRV=0` 이라 **DRAM 이 아니라 CPU 코어 내부** 결함. DIMM 가설 배제, 과열도 로그상 근거 없음(스로틀 0건). 같은 날 오전 세그폴트 2회(09:50·09:57)를 요청 수로 정규화하니 **설정이 40여 회 재시작 내내 완전히 동일한데 크래시율이 07-25 부터 9.1배** — 특히 **07-23 은 전 기록 최다 요청(10,217건)인데 크래시 0건**. 정적 소프트웨어 버그로는 불가능한 변화라 **039 의 AWQ/Marlin 가설과 프리즈/세그폴트 분리를 둘 다 철회**하고, **열화된 CPU 하나로 두 증상을 통합 설명**하는 것으로 결론. 하드웨어 실체가 중고 **i7-7820X (Xeon 아님, 소비자용 HEDT)** + **BIOS F1/2017 출시 당일 펌웨어**라는 점이 이 결론과 부합. rasdaemon 도입해 CE 상시 기록 시작. devlog 040. **다음 작업은 BIOS 업데이트** — 남은 분기가 "실리콘 열화(A)" vs "전압/설정 부족(B)" 이고 B 는 BIOS 로 공짜 해결되므로 먼저 시도, 그래도 MCE 가 뜨면 A 확정 → CPU 교체. `--quantization awq` 실험은 **취소**._
