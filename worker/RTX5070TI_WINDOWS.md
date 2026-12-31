# RTX 5070 Ti (Windows + WSL2) 워커

연구실 PC 의 RTX 5070 Ti 16 GB 에 Windows WSL2 로 워커를 띄운 기록이다. 설치 순서의 바탕은 [README.md](README.md) 의 "새 기계에 설치하기" 이고, 여기는 Windows 에서 다른 점과 이 기계에서 확인한 것만 적는다. 주소·키는 적지 않는다(키는 그 PC 의 `api_key` 파일과 운영 서버 `.env` 에만).

**표시**: ✅ 확인함 · ❓ 그 PC 에서 아직 확인 못 함(그 PC 의 설치 기록을 받으면 채운다).

## 지금 상태 (2026-12-31)

| 항목 | 값 |
|---|---|
| ocrserver 등록 이름 | `rtx5070ti` (`OCR_REMOTE_BACKENDS`, 쪽마다 `backend` 에 저장) ✅ |
| 모델 | `chandra-ocr-2-Q8_0` ✅ — 자동 선택인지 `CHANDRA_QUANT=Q8_0` 고정인지 ❓ |
| slots | 1 ✅ (아래 "한 번에 여러 쪽" 으로 늘릴 예정) |
| 워커 이미지 | 0.2.2 ❓ (태그 확인 필요) |
| 운영 서버에서 | `/health` 200 (6 ms), 키 없는 `/v1/models` 401 ✅ |
| 등록 | 12-31 03:20 UTC wrapper 재시작 뒤 `[backends] rtx5070ti up` ✅ |
| 첫 3분 | 22쪽, 쪽당 평균 **8.7초** (1–19초), 실패 0 ✅ |

같은 3분 동안 paleoserver(RTX 3060 Ti 8 GB, Q8_0)는 10쪽, 평균 19.2초였다. 쪽 크기가 서로 달라 정확한 비교는 아니지만, 지금 원격 워커 중 쪽당 가장 빠르다.

## Windows 에서 다른 점

### 1. 드라이버와 WSL

- 드라이버는 **Windows 쪽에만** 설치한다(Blackwell 이라 R570 이상). WSL 안에 NVIDIA 드라이버를 깔지 않는다. WSL 안 `nvidia-smi` 는 Windows 드라이버를 빌려 쓴다.
- WSL2 + Ubuntu. 배포판 이름 ❓ (설치 경로로 보아 `Ubuntu`. 아래 명령의 `-d` 에 그 이름을 쓴다)
- Docker: WSL 안에 Docker Engine + NVIDIA Container Toolkit 을 설치하는 쪽을 권했다(Docker Desktop 은 기관 규모에 따라 유료 라이선스 대상) ❓ 실제로 무엇을 썼는지
- 파일(설정·모델)은 WSL 의 ext4 쪽(`/home/...`)에 둔다. `/mnt/c` 는 느리다.
- KOPRI 망: WSL Ubuntu 에도 기관 CA 를 넣어야 모델을 받는다(`/usr/local/share/ca-certificates/` + `update-ca-certificates`). compose 가 `/etc/ssl/certs/ca-certificates.crt` 를 컨테이너에 붙인다.

### 2. 바깥에서 들어오게 하기

WSL2 는 기본(NAT)으로는 바깥에서 닿지 않는다. 두 방법이 있고, 워커의 `ALLOW`(들어올 수 있는 한 주소)가 달라진다.

| 방법 | 설정 | 워커가 보는 주소 → `ALLOW` |
|---|---|---|
| mirrored (권장) | `%UserProfile%\.wslconfig` 의 `[wsl2]` 에 `networkingMode=mirrored`, 그리고 `wsl --shutdown` | ocrserver 운영 서버의 주소 그대로 |
| `netsh interface portproxy` | Windows 가 포트를 WSL 로 넘긴다 | Windows 쪽 내부 주소로 바뀐다: ocrserver 주소로 막을 수 없게 된다 |

이 PC 는 `open-to-ocrserver.ps1` 이 "→ 워커 전달" 을 설정했다 ❓ 어느 방법인지, 스크립트 내용. 운영 서버에서 키 없이 401 이 나오므로(403 이 아님) 지금 `ALLOW` 는 맞다.

Windows 방화벽: 들어오는 TCP 8190 을 **ocrserver 운영 서버 주소에서만** 허용 ✅ (스크린샷의 확인 표).

`.wslconfig` 에 `memory=` 를 넉넉히(예: 24GB) 준다. compose 의 `mem_limit: 12g` 가 들어갈 수 있어야 한다.

### 3. WSL 이 꺼지지 않게

WSL 은 열린 창이 없으면 몇 분 뒤 꺼지고, 그러면 워커도 꺼진다. 이 PC 에는 "WSL 유지 작업" 이 실행 중이다 ✅ (내용 ❓). 권했던 방법은 작업 스케줄러의 로그온 시 작업:

```
wsl.exe -d <배포판> -u root -- sleep infinity
```

Windows 를 재부팅하면: 로그온 → 유지 작업 → WSL → dockerd → compose 의 `restart: unless-stopped` 순으로 워커가 다시 뜬다. ❓ 재부팅 뒤 사람이 손대지 않고 다시 뜨는지 아직 보지 않았다. WSL 안에서 dockerd 가 자동으로 뜨려면 `/etc/wsl.conf` 의 `[boot] systemd=true` 가 필요하다.

### 4. 전력 제한

첫 원격 워커(paleoserver)의 GPU 가 전부하 약 2시간 뒤 버스에서 떨어진 적이 있다(README "시험한 것"). 5070 Ti 도 한도를 낮춰 돌린다. 기본 한도는 300 W, 220 W 쯤에서 시작한다.

**Windows 관리자 PowerShell 에서** (WSL 안에서는 바꿀 수 없다):

```
nvidia-smi -q -d POWER          # 바꿀 수 있는 범위
nvidia-smi -pl 220
schtasks /Create /TN "GPU power limit" /SC ONSTART /RU SYSTEM /RL HIGHEST /TR "C:\Windows\System32\nvidia-smi.exe -pl 220"
```

`-pl` 은 재부팅하면 풀리므로 마지막 줄의 부팅 시 작업으로 다시 건다.

WSL 에서 `nvidia-smi --query-gpu=power.limit --format=csv` 가 220 W 로 보이면, 워커 `.env` 에 `POWER_MAX_W=230` 을 넣고 `docker compose up -d`. 한도가 풀린 채로 부팅되면 워커가 모델을 올리지 않고 로그만 남긴다. ❓ WSL 안에서 power.limit 이 제대로 읽히는지, 220 W 에서 쪽당 시간이 얼마나 느는지

### 5. GPU 장치 접근 끊김 (0.2.2 의 `docker-compose.devices.yml`)

WSL 에는 `/dev/nvidia0` 같은 장치 파일이 없다(`/dev/dxg` 로 간다). `COMPOSE_FILE=...devices.yml` 은 **쓰지 않는다**. 접근이 끊기면 0.2.2 의 자가 종료·재시작이 처리한다.

## 한 번에 여러 쪽

16 GB 에 Q8_0 하나(약 7 GB)만 올라가 있어 메모리가 많이 남는다. 쪽을 둘 이상 같이 읽으면 GPU 를 더 쓴다.

- 메모리: 슬롯 하나 늘 때마다 약 620 MiB (RTX 8000 에서 F16 으로 잼, 문맥 18,000/쪽; KV 는 모델 양자화와 관계없다). 16 GB 면 Q8_0 × 3 슬롯도 들어간다. F16 × 2 도 약 10.4 GB 로 들어간다(품질은 Q8_0 과 같은 수준, devlog 078).
- 속도: ❓ 아직 재지 않았다. 이미지 인코딩(mmproj)은 슬롯끼리 나눠 쓰고, 글자 생성은 묶어서 하므로 2 슬롯이면 대략 1.5배 안팎을 기대한다. 실제로 재 본다.

순서 (**워커 먼저, 그다음 ocrserver**. 거꾸로 하면 두 번째 쪽이 워커 안에서 줄을 서서 시간만 잡아먹는다):

1. 워커 `.env` 에 `PARALLEL=2` (0.2.3 이미지. 0.2.2 이면 compose 의 `model` 에 `command: ["--ctx-size", "36000", "--parallel", "2"]`), `docker compose up -d`. 로그에 `n_slots = 2` 가 보이면 된다.
2. 운영 서버 `.env` 의 `rtx5070ti` 항목 `"slots":1` → `2`, `docker compose up -d --no-deps wrapper`.
3. 한 시간쯤 뒤 이 워커의 쪽당 시간과 시간당 쪽 수를 1 슬롯 때와 비교한다. 시간당 쪽 수가 늘지 않으면 1 로 되돌린다.

## 그 PC 에서 받아야 할 것 (❓ 모음)

- 네트워크: mirrored 인지 portproxy 인지, `open-to-ocrserver.ps1` 전체
- 배포판 이름, Docker Engine / Docker Desktop, 워커 이미지 태그
- Q8_0 이 자동 선택인지 고정인지 (자동이면 화면이 메모리를 4 GB 넘게 쓰는 것)
- WSL 유지 작업의 내용, 재부팅 뒤 손대지 않고 다시 뜨는지
- WSL 안에서 power.limit 이 읽히는지
