# 083 — 원격 OCR worker 0.2.2: 양보 뒤 GPU 접근을 잃으면 스스로 다시 뜬다

2026-12-31. paleoserver 의 worker 0.2.1 이 GPU 양보 뒤 8시간 동안 다시 올라오지 못했다(pm - paleoserver 보고).

## 무슨 일이 있었나

- 12-30 23:23 KST 에 `yield` 파일이 생겨 모델을 정상으로 내렸다. 양보가 끝난 뒤에도 `not serving: GPU 0 has 0 MiB free; Q8_0 needs 7168` 만 남고 올라오지 않았다.
  호스트의 `nvidia-smi` 는 정상이고 GPU 는 비어 있었다(103 MiB). 컨테이너 안 `nvidia-smi` 는 `Failed to initialize NVML: Unknown Error`. 12-31 07:26 `docker restart` 로 바로 풀렸다.
- 환경: cgroup v2, systemd cgroup driver, Docker 29.1.3, NVIDIA Container Toolkit 1.20.3.
- 원인(그쪽 진단, NVIDIA 의 알려진 문제와 맞음): `deploy.resources` 의 GPU 예약만 쓰면 컨테이너 scope 의 systemd `DeviceAllow` 에 NVIDIA 장치가 없다.
  systemd 가 장치 규칙을 다시 적용하면(`daemon-reload` 등) 컨테이너가 장치 접근을 잃는다. 모델이 떠 있는 동안은 이미 연 장치를 계속 쓰므로 드러나지 않는다. 그날 밤의 계기는 확인하지 못했다.
- 우리 쪽 잘못: `gpu()` 가 `nvidia-smi … | head | awk printf "%d"` 라서, 오류 문장이 `0 0 0` 으로 바뀌었다. GPU 가 꽉 찬 것처럼 보였고, 오류는 어디에도 남지 않았다.

## 바꾼 것 (worker 0.2.2)

- `entrypoint.sh`
  - `gpu()` 가 `nvidia-smi` 의 종료 코드와 첫 줄을 본다. 실패하면 `nvidia-smi failed (exit N): <첫 줄>` 을 돌려주고 1 을 낸다. 시작할 때 실패하면 그 문장으로 끝난다(69).
  - 서빙 루프: 실패를 로그에 남기고(바뀔 때만), 모델이 떠 있으면 내린다. `NVSMI_FAIL_EXIT_S`(기본 60초, 0 이면 끔) 동안 계속 실패하면 70 으로 끝난다.
    compose 의 `restart: unless-stopped` 가 새로 띄우고, 새 컨테이너는 장치 접근을 다시 받는다(그쪽 `docker restart` 와 같은 효과). 다시 답하면 `nvidia-smi answers again after N s`.
  - `die()` 가 메시지 뒤에 종료 코드까지 찍던 것(`say "$*"`)을 고쳤다.
- `docker-compose.devices.yml` (새 파일, 선택): `model` 에 `/dev/nvidiactl`, `/dev/nvidia0`, `/dev/nvidia-uvm`, `/dev/nvidia-uvm-tools` 를 넘긴다. 장치가 `DeviceAllow` 에 들어가 재시작도 필요 없다.
  기본 compose 에 넣지 않은 이유: Docker Desktop·WSL 에는 `/dev/nvidia0` 이 없어 compose 가 뜨지 않고(5070 Ti Windows PC 계획), GPU 가 여럿이면 번호가 다르다. 켜는 법: `.env` 에 `COMPOSE_FILE=docker-compose.yml:docker-compose.devices.yml`.
- README: "GPU 접근이 끊길 때" 절, 설치 단계의 복사 목록과 `.env` 예시. NVIDIA 의 호스트 쪽 방법(`nvidia-ctk system create-dev-char-symlinks --create-all` + udev 규칙)도 적었다.
- 이미지 태그 0.2.2 (Dockerfile 라벨, compose 기본값).

## 시험

- 가짜 `nvidia-smi` 로 `gpu()`: 정상 → `7651 103 200 NVIDIA GeForce RTX 3060 Ti, 8192 MiB`, NVML 오류 → `nvidia-smi failed (exit 255): Failed to initialize NVML: Unknown Error`, 출력 없음 → `… (exit 9): no output`.
- 전체 스크립트(모델을 올리지 않게 남은 메모리 100 MiB): 오류 4초 → `answers again after 4 s` → 다시 오류 → `NVSMI_FAIL_EXIT_S=5` 뒤 종료 코드 70.
- compose 두 파일을 합친 설정이 `docker compose config` 를 통과.
- 실제 GPU 에서 장치 접근을 잃은 상황은 재현하지 않았다. 이미지 빌드·push 는 paleoserver 쪽(지난번과 같이).
