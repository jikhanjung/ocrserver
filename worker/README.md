# Chandra worker

Chandra OCR 2를 GPU 하나로 한 쪽씩 읽는 worker. ocrserver wrapper가 HTTP로 부른다(`OCR_REMOTE_BACKENDS`, devlog 076). 다른 기계에서 따로 띄우는 compose 프로젝트다. 처음 만든 곳은 PaperMeister 저장소였고 12-18 에 이리로 옮겼다(devlog 077).

## 이미지 `koprifossillab/chandra-ocr-worker`

이 폴더의 `Dockerfile`로 만든다. llama.cpp 공식 이미지(digest 고정)에 시작 스크립트만 얹었고, **모델은 들어 있지 않다.** 처음 시작할 때 GPU의 남은 메모리를 보고 하나를 `/models`에 받는다.

| 남은 GPU 메모리 | 받는 것 | 크기 |
|---|---|---|
| 12 GiB 이상 | F16 (원본과 같은 정밀도) | 9.7 GB + 0.7 GB |
| 7 GiB 이상 | Q8_0 (8비트) | 5.2 GB + 0.7 GB |
| 그보다 적음 | 자리가 날 때까지 기다린다(`CHANDRA_QUANT=Q6_K`로 억지로 — 시험 안 함) | |

- `CHANDRA_QUANT=F16|Q8_0|Q6_K`로 직접 고를 수 있다.
- 받는 곳은 `prithivMLmods/chandra-ocr-2-GGUF`의 한 리비전이고, 파일마다 sha256을 확인한다(`models.txt`). 다음 시작부터는 받지 않는다.
- 키가 없으면 시작하지 않는다: `/run/secrets/api_key`, `API_KEY_FILE`, `LLAMA_API_KEY` 중 하나. `/health`만 키 없이 열린다.
- HTTPS를 다시 서명하는 망(KOPRI)에서는 호스트의 CA 묶음을 붙이고 `CURL_CA_BUNDLE`로 가리킨다.
- `docker run … which`: 고를 모델만 말한다. `… fetch`: 받기만 한다.
- 0.2.0 부터 GPU 를 다른 작업에 양보한다: 아래 [GPU 를 다른 작업과 나눠 쓰기](#gpu-를-다른-작업과-나눠-쓰기-020).

**모델 라이선스**: Datalab의 modified OpenRAIL-M([MODEL_LICENSE](https://github.com/datalab-to/chandra/blob/master/MODEL_LICENSE)). 연구·개인 용도, 또는 매출·투자 각 200만 달러 이하 조직만 쓸 수 있고, Datalab과 경쟁하는 서비스에는 못 쓴다. 이미지는 모델을 배포하지 않는다. 받는 사람이 이 조건을 따른다.

빌드·올리기(저장소 루트에서):

```bash
docker build -t koprifossillab/chandra-ocr-worker:X.Y.Z -t koprifossillab/chandra-ocr-worker:latest worker
docker push koprifossillab/chandra-ocr-worker:X.Y.Z && docker push koprifossillab/chandra-ocr-worker:latest
```

## 새 기계에 설치하기

워커 기계(GPU 가 있는 쪽)와 ocrserver 운영 서버(wrapper 가 도는 쪽) 양쪽에서 한다. 아래 예시는 설정을 `/srv/chandra-ocr-worker`, 모델을 `/data/chandra-ocr-worker/models` 에 둔다고 가정한다. 다른 곳이어도 된다.

### 0. 필요한 것 (워커 기계)

- NVIDIA GPU 하나, 남은 메모리 7 GiB 이상 (12 GiB 이상이면 F16)
- NVIDIA 드라이버, Docker + compose 플러그인, NVIDIA Container Toolkit
  - 확인: `docker run --rm --gpus all ubuntu nvidia-smi` 가 GPU 를 보여야 한다
- 모델 폴더에 빈 자리 약 11 GB (F16) 또는 6 GB (Q8_0)
- ocrserver 운영 서버에서 이 기계의 포트(기본 8190)로 닿아야 한다. 방화벽이 있으면 그 주소만 연다.

### 1. 파일과 폴더 (워커 기계)

```bash
git clone https://github.com/jikhanjung/ocrserver.git   # 또는 worker/ 의 두 파일만 받아도 된다
R=/srv/chandra-ocr-worker
M=/data/chandra-ocr-worker/models
sudo mkdir -p $R $M && sudo chown 1000:1000 $M          # 컨테이너가 uid 1000 으로 모델을 쓴다
sudo chown $USER $R
mkdir $R/signal                                         # 양보 신호 폴더. 미리 만들어야 한다(없으면 docker 가 root 소유로 만든다)
cp ocrserver/worker/docker-compose.yml ocrserver/worker/docker-compose.devices.yml ocrserver/worker/gate.conf.template $R/
```

### 2. API 키 (워커 기계)

```bash
cd $R
umask 077 && openssl rand -hex 32 > api_key             # 키는 이 파일에만. 화면·채팅·저장소에 남기지 않는다
sudo chown 1000:1000 api_key && sudo chmod 600 api_key  # 컨테이너(uid 1000)만 읽는다
```

ocrserver 운영자에게 키를 넘길 때는 메신저 기록이 남지 않는 방법을 쓴다. 다시 볼 때는 `sudo cat api_key`.

### 3. `.env` (워커 기계, `$R/.env`)

```bash
BIND=0.0.0.0                 # 또는 ocrserver 가 닿는 이 기계의 주소 하나. 127.0.0.1 이면 이 기계 안에서만
PORT=8190
ALLOW=<ocrserver 운영 서버의 주소>  # 이 주소만 들어온다. 이 기계에서 본 주소(NAT 뒤라면 바깥 주소)
MODELS_DIR=/data/chandra-ocr-worker/models
# CHANDRA_QUANT=Q8_0         # 자동 선택 대신 고정할 때 (auto | F16 | Q8_0 | Q6_K)
# PARALLEL=2                 # 동시에 읽는 쪽 수 (0.2.3~, 기본 1). 하나 늘 때마다 약 620 MiB. ocrserver 쪽 slots 도 같게
# POWER_MAX_W=150            # GPU 전력 한도가 이보다 높으면 모델을 올리지 않는다(재부팅으로 -pl 이 풀린 경우)
# SIGNAL_DIR=./signal        # 양보 신호 폴더 (아래)
# UP_AFTER_S=300             # 양보한 뒤 GPU 가 이만큼 비어 있어야 다시 올라온다
# OTHERS_MIB=1024            # GPU 사용량이 우리 모델만 있을 때보다 이만큼 늘면 양보
# WORKER_TAG=0.1.0
# COMPOSE_FILE=docker-compose.yml:docker-compose.devices.yml   # 리눅스 호스트만 (아래 "GPU 접근이 끊길 때")
```

HTTPS 를 다시 서명하는 망이 아니면 CA 관련 설정은 그대로 두어도 된다. RHEL 계열은 compose 의 `/etc/ssl/certs/ca-certificates.crt` 를 `/etc/pki/tls/certs/ca-bundle.crt` 로 바꾼다.

### 4. 띄우고 확인 (워커 기계)

```bash
cd $R
sudo nvidia-smi -pl <와트>           # 처음엔 전력 제한을 낮춰 본다(재부팅하면 풀린다). 아래 "아직 시험 안 한 것" 참고
docker compose run --rm model which  # 이 GPU 가 받을 모델만 말한다 (F16 / Q8_0)
docker compose up -d                 # 처음엔 모델을 받느라 수 분, 다음부터는 10초 안쪽
docker compose logs -f model         # "GPU 0: … → Q8_0", "serving chandra-ocr-2-Q8_0" 를 본다
```

ocrserver 운영 서버에서:

```bash
W=http://<워커 주소>:8190
curl -s $W/health                                      # {"status":"ok"} — 키 없이
curl -s -o /dev/null -w '%{http_code}\n' $W/v1/models  # 401 — 키가 없으면 막힌다
curl -s -H "Authorization: Bearer $(cat <키 파일>)" $W/v1/models   # 모델 이름(chandra-ocr-2-Q8_0 등)
```

다른 주소에서 오면 403, 다른 경로는 404 다.

### 5. ocrserver 에 등록 (운영 서버)

`/srv/ocrserver/.env` 의 `OCR_REMOTE_BACKENDS` 에 이 워커를 더한다. 한 줄의 JSON 목록이다. 이 파일은 저장소에 넣지 않는다.

```bash
OCR_REMOTE_BACKENDS='[{"name":"gpu2","url":"http://<워커 주소>:8190","key":"<키>","model":"chandra-ocr-2-Q8_0","label":"chandra-ocr-2 Q8_0","slots":1}]'
```

| 필드 | 뜻 |
|---|---|
| `name` | 쪽마다 저장되는 `backend` 값, 로그 이름. 짧게 |
| `url` | 워커 주소 (끝의 `/` 없이) |
| `key` | 2 단계의 키 |
| `model` | 요청에 보내는 모델 이름. 4 단계 `/v1/models` 가 말한 것 |
| `label` | 쪽마다 저장되는 `model` 값, 상태 화면 표시 |
| `slots` | 동시에 보낼 쪽 수. 워커 `.env` 의 `PARALLEL` 과 같게(기본 1). 워커를 먼저 바꾸고 이 값을 올린다 |

```bash
cd /srv/ocrserver && docker compose up -d --no-deps wrapper
curl -s localhost:8080/api/services | python3 -c 'import json,sys; print(json.load(sys.stdin)["ocr_backends"]["remote"])'
```

`remote` 에 `"status": "ok"` 로 보이면 된다. 로컬 chandra 가 다 찼을 때 이 워커로 쪽이 간다. wrapper 로그의 `[backends] gpu2 up` 과, 처음 몇 쪽의 결과도 본다.

### 멈추기·키 바꾸기·빼기

- 멈추기: `docker compose stop` (워커 기계). 언제든 된다: 읽던 쪽은 wrapper 가 다른 곳에서 처음부터 다시 읽고, 워커가 쉬는 동안엔 쪽을 보내지 않는다.
- 키 바꾸기: 2 단계를 다시 하고 `docker compose up -d --force-recreate`, 운영 서버의 `.env` 도 바꾸고 wrapper 를 다시 띄운다.
- 빼기: 운영 서버 `.env` 에서 그 항목을 지우고 `docker compose up -d --no-deps wrapper`.

## GPU 를 다른 작업과 나눠 쓰기 (0.2.0~)

워커는 모델 서버를 직접 켜고 끈다(2초마다 확인). 아래 중 하나라도 해당하면 모델을 내려 GPU 메모리를 모두 비운다. 그동안 `/health` 가 실패하므로 wrapper 는 이 워커에 쪽을 보내지 않고, 읽던 쪽은 다른 곳에서 처음부터 다시 읽는다. 워커 컨테이너는 계속 떠 있다. ocrserver 쪽에서 할 일은 없다: 하루에 여러 번 오르내려도 된다.

| 경우 | 동작 |
|---|---|
| `SIGNAL_DIR` 에 `yield` 파일이 있다 | 바로 내린다(시험: 1.4초). 파일이 있는 동안 올라오지 않는다 |
| GPU 사용량이 우리 모델만 있을 때보다 `OTHERS_MIB`(1,024 MiB) 이상 늘었다 | 다른 프로그램이 시작한 것으로 보고 내린다(시험: 5초). 쪽을 읽는 동안 우리 몫은 약 100 MiB 만 는다 |
| GPU 전력 한도가 `POWER_MAX_W` 보다 높다 | 올리지 않고 로그만 남긴다. 한도는 호스트에서 건다(`sudo nvidia-smi -pl 150`, 재부팅하면 풀린다) |
| 남은 메모리가 모델에 모자란다 (F16 12,288 / Q8_0 7,168 MiB) | 올리지 않는다 |

다시 올라오는 것은 위 조건이 모두 풀린 상태가 `UP_AFTER_S`(300초) 이어진 뒤다. 컨테이너를 띄울 때 GPU 가 바로 비어 있으면 기다리지 않는다. 띄울 때 막혀 있었으면 한 번 내려간 것과 같이 기다린다(0.2.1: 다른 작업의 두 GPU 단계 사이 1초 틈에 올라오던 것).

컨테이너 안에서는 `nvidia-smi` 가 다른 프로세스를 보여 주지 않는다(PID 네임스페이스). 그래서 "다른 프로그램"은 메모리 사용량으로만 판단한다. 큰 GPU 에서는 다른 프로그램이 떠 있어도 남은 메모리가 넉넉하면 `UP_AFTER_S` 뒤 다시 올라와 함께 돈다. 8 GB 카드에서는 남은 메모리가 모자라 함께 돌지 않는다.

**다른 작업에서 쓰는 법.** 메모리가 차서 다른 작업이 먼저 죽지 않도록, GPU 를 쓰기 직전에 신호를 세우고 메모리가 빌 때까지 기다린다.

```bash
SIG=/srv/chandra-ocr-worker/signal
touch $SIG/yield
for i in $(seq 60); do                       # 보통 몇 초면 빈다
    free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 0)
    [ "$free" -ge 6000 ] && break; sleep 1   # 6000: 그 작업에 필요한 MiB
done
… GPU 작업 …
rm -f $SIG/yield                             # 실패해도 지우도록 trap 을 걸어 두면 좋다
```

`yield` 를 만드는 계정이 `signal/` 에 쓸 수 있어야 한다. 컨테이너는 이 폴더를 읽기만 한다.

### GPU 접근이 끊길 때 (0.2.2~)

cgroup v2 + systemd cgroup driver 호스트에서 `deploy.resources` 로만 GPU 를 받은 컨테이너는, systemd 가 장치 규칙을 다시 적용하면(apt upgrade 중 `daemon-reload` 등) GPU 접근을 잃는다. 컨테이너 안 `nvidia-smi` 가 `Failed to initialize NVML: Unknown Error` 를 낸다. 모델이 떠 있는 동안은 드러나지 않고, 양보 뒤 다시 올릴 때 나타난다(paleoserver 12-30, 8시간 동안 못 올라옴).

- 0.2.2 부터 워커는 `nvidia-smi` 실패를 그대로 로그에 남기고(전에는 "0 MiB free" 로 보였다), `NVSMI_FAIL_EXIT_S`(60초) 동안 계속 실패하면 스스로 끝난다. compose 의 `restart: unless-stopped` 가 새로 띄우면 장치 접근이 돌아온다. `docker run` 으로 띄울 때는 `--restart unless-stopped` 를 준다.
- 재시작조차 없게 하려면, 리눅스 호스트에서 `.env` 에 `COMPOSE_FILE=docker-compose.yml:docker-compose.devices.yml` 를 넣는다. 장치 파일을 직접 넘겨 systemd 의 허용 목록(DeviceAllow)에 들어가게 한다. GPU 가 여럿이면 파일 안의 `/dev/nvidia0` 번호를 맞춘다. Docker Desktop·WSL 에는 이 장치 파일이 없으니 쓰지 않는다.
- 호스트 전체에 거는 NVIDIA 의 방법: `sudo nvidia-ctk system create-dev-char-symlinks --create-all` 과 그 udev 규칙(NVIDIA Container Toolkit 문제 해결 문서).

## 시험한 것·아직 안 한 것

- **F16 과 자동 선택 (12-21, devlog 078)**: Quadro RTX 8000(48 GB, 남은 29.8 GB)에서 `→ F16` 을 골라 받고 떴다. 쓰는 메모리 약 9.8 GB. RTX 3060 Ti 8 GB 에서는 `→ Q8_0` (12-20).
- **품질 (devlog 078)**: PDF 글자가 정답인 22쪽에서 F16·Q8_0·운영 vLLM 이 같은 수준이다(단어 오차 3.4% 안팎, 차이는 쪽 한두 개가 만든다). F16 과 Q8_0 은 34쪽 중 대부분 같은 글을 낸다(단어 차이 중앙값 0%). 메모리가 넉넉해도 F16 이 낫다는 근거는 없다.
- **8 GB 카드의 여유**: 쉬고 있는 RTX 3060 Ti 의 남은 메모리가 7,651 MiB 였다. Q8_0 기준 7,168 MiB 보다 약 480 MiB 많을 뿐이라, 화면을 띄우는 8 GB 카드는 올라오지 못할 수 있다(그때는 기다린다).
- 첫 기계의 GPU 가 전부하 약 2시간 뒤 버스에서 떨어진 적이 있다(Xid 79, 12-17). 원인은 모른다. 새 기계는 처음엔 전력 제한을 낮춰(`nvidia-smi -pl`) 돌리고 `POWER_MAX_W` 를 건다.
- RHEL 계열은 CA 묶음이 `/etc/pki/tls/certs/ca-bundle.crt` 다(compose 는 Debian/Ubuntu 경로).
- 컨테이너는 uid 1000 으로 돈다: `api_key` 와 모델 폴더를 uid 1000 이 읽을 수 있어야 한다.
- **한 번에 여러 쪽 (12-31, 0.2.3)**: `PARALLEL` 로 llama.cpp 의 슬롯을 늘린다. 쪽마다 문맥 18,000 이 따로 잡힌다(`--ctx-size` = CTX × PARALLEL). RTX 8000 에서 F16 기준 GPU 메모리는 1 슬롯 9,796 / 2 슬롯 10,414 / 3 슬롯 11,032 MiB: 하나에 약 620 MiB. 그래서 필요한 남은 메모리(위 표의 12 / 7 GiB)에 슬롯 하나마다 640 MiB 를 더한다. 쪽당 속도가 얼마나 느는지는 아직 재지 않았다. 0.2.2 에서는 compose 에 `command: ["--ctx-size", "36000", "--parallel", "2"]` 를 주면 같다(뒤에 준 값이 이긴다, 확인함).
- Windows WSL 에서 돌린 기록: [RTX5070TI_WINDOWS.md](RTX5070TI_WINDOWS.md). Docker Desktop 은 시험하지 않았다.
