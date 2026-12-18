# 077 — 원격 OCR worker 이미지를 이 저장소로 (`worker/`)

2026-12-18. PaperMeister 쪽 사용자가 제안하고 이쪽 사용자가 받았다. 원격 worker 는 이 저장소의 wrapper(0.3.31, devlog 076)가 쓰고 제어하므로, 이미지 소스와 설명서도 여기서 맡는다. 각 GPU 기계는 띄우기만 한다.

## 옮긴 것

PaperMeister `server/deploy/chandra-worker/` → `worker/`:

- `Dockerfile`: llama.cpp server-cuda (digest 고정) + `entrypoint.sh` + `models.txt`. 모델은 넣지 않는다.
- `entrypoint.sh`: 남은 GPU 메모리 ≥12 GiB → F16, ≥7 GiB → Q8_0, 그보다 적으면 시작하지 않음(`CHANDRA_QUANT` 로 강제). `prithivMLmods/chandra-ocr-2-GGUF` 한 리비전에서 한 번 받아 sha256 확인. 키 없으면 시작하지 않음. 모델 이름 `chandra-ocr-2-<QUANT>`. `which`·`fetch` 하위 명령.
- `docker-compose.yml` + `gate.conf.template`: nginx 게이트가 `ALLOW` 한 주소만 받는다. `/health` 만 키 없이.
- `README.md`.

이 저장소에 맞춰 바꾼 곳: 내부 IP 와 그 기계의 경로를 뺐고, devlog 번호와 이미지 라벨의 source URL 을 이 저장소로 고쳤다. "아직 시험 안 한 것" 절을 붙였다. 동작은 바꾸지 않았다.

## 정한 것

- 이미지 이름은 `koprifossillab/chandra-ocr-worker` 그대로 (연구실 Docker Hub 계정). `0.1.0` = `latest`, 공개, 압축 2.66 GB. 다시 빌드하지 않았다.
- **등록된 worker 목록(주소·키)은 저장소에 두지 않는다.** 운영 서버 `/srv/ocrserver/.env` 의 `OCR_REMOTE_BACKENDS` 에만 있다.

## 확인

Hub 의 `0.1.0` 맨 위 레이어(2,485 바이트)만 받아 풀었다: `models.txt` 는 여기와 같고, `entrypoint.sh` 는 PaperMeister 쪽 원본과 같다(여기와는 주석 한 줄만 다르다). 이미지 라벨의 source 는 다음 빌드부터 이 저장소를 가리킨다.

## 아직 시험 안 한 것

- GPU 로 모델을 고르는 부분과 F16 은 실제 GPU 에서 돈 적이 없다. 첫 기계(RTX 3060 Ti 8 GB)는 이미지가 생기기 전에 GPU 가 버스에서 떨어졌다(12-17 06:44 KST, Xid 79, 전부하 1시간 52분 뒤; 71 °C·96 % 였음). 그 기계는 재부팅이 필요하고 원인은 모른다. 처음 띄우는 기계에서 `GPU 0: … → F16/Q8_0` 로그 줄과 첫 쪽들을 본다.
- 그 고장 동안 wrapper 는 읽던 1쪽을 로컬에서 다시 읽었고(ok), 이어서 로컬 혼자 710쪽을 실패 없이 읽었다. "worker 가 갑자기 죽는 경우"가 실제로 일어나 설계대로 처리된 것이다.
- 새 기계는 처음엔 전력 제한을 낮춰 돌리길 권한다.
