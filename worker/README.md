# Chandra worker

Chandra OCR 2를 GPU 하나로 한 쪽씩 읽는 worker. ocrserver wrapper가 HTTP로 부른다(`OCR_REMOTE_BACKENDS`, devlog 076). 다른 기계에서 따로 띄우는 compose 프로젝트다. 처음 만든 곳은 PaperMeister 저장소였고 12-18 에 이리로 옮겼다(devlog 077).

## 이미지 `koprifossillab/chandra-ocr-worker`

이 폴더의 `Dockerfile`로 만든다. llama.cpp 공식 이미지(digest 고정)에 시작 스크립트만 얹었고, **모델은 들어 있지 않다.** 처음 시작할 때 GPU의 남은 메모리를 보고 하나를 `/models`에 받는다.

| 남은 GPU 메모리 | 받는 것 | 크기 |
|---|---|---|
| 12 GiB 이상 | F16 (원본과 같은 정밀도) | 9.7 GB + 0.7 GB |
| 7 GiB 이상 | Q8_0 (8비트) | 5.2 GB + 0.7 GB |
| 그보다 적음 | 시작하지 않는다(`CHANDRA_QUANT=Q6_K`로 억지로 — 시험 안 함) | |

- `CHANDRA_QUANT=F16|Q8_0|Q6_K`로 직접 고를 수 있다.
- 받는 곳은 `prithivMLmods/chandra-ocr-2-GGUF`의 한 리비전이고, 파일마다 sha256을 확인한다(`models.txt`). 다음 시작부터는 받지 않는다.
- 키가 없으면 시작하지 않는다: `/run/secrets/api_key`, `API_KEY_FILE`, `LLAMA_API_KEY` 중 하나. `/health`만 키 없이 열린다.
- HTTPS를 다시 서명하는 망(KOPRI)에서는 호스트의 CA 묶음을 붙이고 `CURL_CA_BUNDLE`로 가리킨다.
- `docker run … which`: 고를 모델만 말한다. `… fetch`: 받기만 한다.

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
cp ocrserver/worker/docker-compose.yml ocrserver/worker/gate.conf.template $R/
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
# WORKER_TAG=0.1.0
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
| `slots` | 동시에 보낼 쪽 수. 워커가 `--parallel 1` 이므로 1 |

```bash
cd /srv/ocrserver && docker compose up -d --no-deps wrapper
curl -s localhost:8080/api/services | python3 -c 'import json,sys; print(json.load(sys.stdin)["ocr_backends"]["remote"])'
```

`remote` 에 `"status": "ok"` 로 보이면 된다. 로컬 chandra 가 다 찼을 때 이 워커로 쪽이 간다. wrapper 로그의 `[backends] gpu2 up` 과, 처음 몇 쪽의 결과도 본다.

### 멈추기·키 바꾸기·빼기

- 멈추기: `docker compose stop` (워커 기계). 언제든 된다: 읽던 쪽은 wrapper 가 다른 곳에서 처음부터 다시 읽고, 워커가 쉬는 동안엔 쪽을 보내지 않는다.
- 키 바꾸기: 2 단계를 다시 하고 `docker compose up -d --force-recreate`, 운영 서버의 `.env` 도 바꾸고 wrapper 를 다시 띄운다.
- 빼기: 운영 서버 `.env` 에서 그 항목을 지우고 `docker compose up -d --no-deps wrapper`.

## 아직 시험 안 한 것 (12-18)

- GPU 메모리를 보고 고르는 부분과 F16 은 실제 GPU 에서 돈 적이 없다. 이미지가 생기기 전에 첫 기계의 GPU 가 고장 났다(Xid 79, 전부하 약 2시간 뒤). 처음 띄우는 기계에서 로그의 `GPU 0: … → F16/Q8_0` 줄과 첫 쪽들을 확인한다.
- 그 고장 때문에 새 기계는 처음엔 전력 제한을 낮춰(`nvidia-smi -pl`) 돌려 보길 권한다.
- RHEL 계열은 CA 묶음이 `/etc/pki/tls/certs/ca-bundle.crt` 다(compose 는 Debian/Ubuntu 경로).
- 컨테이너는 uid 1000 으로 돈다: `api_key` 와 모델 폴더를 uid 1000 이 읽을 수 있어야 한다.
