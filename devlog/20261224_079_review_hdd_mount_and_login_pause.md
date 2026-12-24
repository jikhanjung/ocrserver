# 079 — review 입력이 HDD 대신 NVMe 에 쓰인 일 · 로그인 확인 한 번의 실패로 12시간 멈춘 작업자 (wrapper 0.3.32 · figures_worker 0.3.28)

2026-12-24. 하루에 서로 다른 장애 두 건이 났다. 둘 다 OCR 본문(chandra)에는 영향이 없었고 도판·review 만 멈췄다.

## 1. 리부팅 때 Docker 가 HDD 보다 먼저 떴다

### 무슨 일이 있었나
- 12-23 04:55:16 UTC 에 리부팅이 끝나자 dockerd 가 재시작 정책(restart policy)에 따라 wrapper 를 다시 띄웠다. HDD `/mnt/disk1` 마운트는 그보다 1초 늦은 04:55:17 이었다.
- 그래서 wrapper 의 bind mount `/mnt/disk1/ocrserver/review → /review` 와 `/mnt/disk1/backups/ocrserver → /backup` 이 HDD 가 아니라 마운트 지점 밑 NVMe 폴더에 붙었다.
- wrapper 는 그 뒤 review 입력을 그 폴더에 썼다(1,240개, 144 MB). 반면 호스트에서 도는 figures_worker 는 `/srv/ocrserver/review`(→ HDD 로 가는 링크)를 읽는다. 결과는 `screen failed: review input missing`. 12-23 16:22 ~ 12-24 10:13 KST 사이 383건이 세 번씩 시도한 뒤 gave_up 됐다.
- 12-23 일일 백업은 `backup_db.py` 의 안전장치("/backup 이 원본과 같은 디스크")가 막아서 건너뛰었다. 덕분에 NVMe 에 4 GB 를 쓰는 일은 없었다.

### 고친 것
- 컨테이너 안의 `/review` 를 tar 로 묶어, root 권한의 일회용 컨테이너로 HDD 의 review 폴더에 풀었다. job id 가 겹치는 것은 없었고, 크기 대조도 모두 맞았다. `docker cp` 는 기존 root 소유 폴더에 chmod 를 하다 실패했다. tar 의 `.` 항목이 review 폴더 자체를 root:root 755 로 바꿨는데, 작업자가 jikhanjung 으로 돌기 때문에 jikhanjung 775 로 되돌렸다.
- `docker compose up -d --no-deps --force-recreate wrapper` 를 한 뒤 컨테이너 안에서 `df /review` 가 `/dev/sda` 로 나오는 것을 확인했다. wrapper 가 다시 뜨면서 정기 정리(REVIEW_TTL_DAYS=7)가 돌아, 끝난 지 7일이 넘은 폴더 1,298개를 지웠다. 정상 동작이다. 지난 하루 동안 이 정리는 빈 NVMe 폴더를 대상으로 돌았다.
- 재발 방지: 사용자가 sudo 로 `/etc/systemd/system/docker.service.d/wait-disk1.conf` 에 `[Unit] RequiresMountsFor=/mnt/disk1` 을 넣었다. 이제 `docker.service` 는 `mnt-disk1.mount` 를 Requires·After 로 잡는다. 대가: fstab 이 `nofail` 이라, HDD 가 붙지 않으면 Docker 도 뜨지 않는다. 엉뚱한 디스크에 몰래 쓰는 대신 드러나게 멈추는 쪽을 택했다.
- NVMe 쪽 사본(144 MB)은 이제 HDD 에 가려져 보이지 않는다. 지우려면 HDD 를 내려야 해서 그대로 뒀다.

## 2. 로그인 확인 한 번의 실패로 작업자 전체가 12시간 멈췄다

### 무슨 일이 있었나
- 12-24 10:40 KST 에 사용자가 `apt upgrade -y` 를 실행했다(libc6 2.43-2ubuntu2.9, 커널 7.0.0-56). 이 과정에서 figures_worker 10개가 10:42:26 에 재시작됐다.
- 10:42:47 에 첫 항목을 집은 작업자가 `codex login status` 를 돌렸는데, 출력 없이 0 이 아닌 코드로 끝났다. 0.3.27 의 `check_login()` 은 이것을 곧바로 "ChatGPT login required" 로 판정해 fatal 을 보냈다. 그러자 wrapper 가 작업자 전체를 paused 로 바꿨다.
- paused 는 `POST /figures/worker/resume` 전까지 풀리지 않는 래치다. 22:41 KST 에 손으로 풀 때까지 12시간 동안 도판·review 가 0건이었다. 실제 로그인은 내내 정상이었다(`Logged in using ChatGPT`).

### 고친 것 (figures_worker 0.3.28, wrapper 0.3.32)
- 로그인 확인의 답을 세 가지로 나눴다. `ok`, `out`(CLI 가 로그아웃 상태라고 말함), `unknown`(시간 초과, 시그널로 죽음, 출력 없음, JSON 아님).
- `FIGURES_LOGIN_TRIES`(3)번을 `FIGURES_LOGIN_RETRY_S`(20초) 간격으로 묻는다. 한 번이라도 `ok` 면 통과다. 모든 답이 `out` 일 때만 fatal 이다. `unknown` 이 섞이면 로그만 남기고 항목을 그대로 돌린다. 진짜로 로그아웃됐다면 codex/claude 실행 출력에 fatal 표지가 나와 어차피 멈춘다. codex 와 claude 확인 모두 같은 규칙을 따른다. 기다리는 동안에는 status 를 보내지 않는다(항목 처리 중이므로).
- 자동 해제: 작업자가 빈 claim 을 받을 때마다 wrapper 의 worker 상태를 본다. 정지 사유가 로그인 계열("login required", "not logged in", "please run /login")이면 `FIGURES_LOGIN_RECHECK_S`(300초)마다 다시 확인한다. `ok` 가 나오면 `POST /internal/figures/worker/autoresume {engine}` 을 보낸다.
- wrapper 의 autoresume 은 그 엔진의 정지 사유가 로그인 계열일 때만 해당 정지를 지운다. 사용량 한도나 CLI 없음 같은 정지는 그대로 두고, 이것들은 여전히 `POST /figures/worker/resume` 으로만 풀린다. autoresume 은 다른 `/internal/figures/*` 와 같이 `X-Worker-Token` 이 필요하다. 해제하면 wrapper 로그에 `[figures] autoresume: …` 를 남긴다.
- `/healthz` 에 `figures_worker_paused`(paused_reason/at, claude_paused_reason/at)를 넣었다. 정지가 없으면 이 키가 없다. OCR 서빙은 계속되므로 `status` 는 바꾸지 않는다. 클라이언트가 poll 할 때 정지를 알아챌 수 있게 하려는 것이다. 메일·푸시 같은 실제 알림은 받을 곳이 정해지지 않아 넣지 않았다.

### 시험
- 임시 wrapper 0.3.32 컨테이너(빈 DB): 로그인 사유로 정지 → `/healthz` 에 표시 → codex autoresume 이 `cleared:true` → 표시가 사라짐. 사용량 한도 사유는 `cleared:false`. 토큰이 없으면 403.
- 가짜 codex 로 작업자 함수 시험(재시도 간격 1초):
  - 출력 없이 exit 1 세 번 → inconclusive, 통과(None)
  - "Not logged in" 세 번 → `ChatGPT login required: Not logged in`
  - 처음만 실패하고 다음에 ok → 통과
  - 정상 → 즉시 통과
  - `maybe_auto_resume`: out 이면 정지 유지, ok 면 wrapper 가 정지를 풀었다. 사용량 한도 사유는 아무것도 하지 않았다.
- 배포: wrapper 0.3.32 를 22:51 KST 에 `--no-deps` 로 교체했다. `/healthz` 0.3.32 ok, `/review` 는 `/dev/sda`. llmwrapper 는 0.3.31 그대로다(idle gap 에 교체).
- 작업자 0.3.28 반영은 sudo(`cp` + `systemctl restart`)가 필요해 사용자가 한다.
