# 000 하드웨어 bring-up: 보드 교체부터 RTX 8000 인식까지 (devlog 001 이전)

2026-12-07 에 소급 작성. 원 기록은 당시 ChatGPT 대화(로컬 사본 `work/chatgpt_history/`, gitignore). 대화에 날짜가
없어서 정확한 날짜는 모르고 "2026-05 초, 001(05-12) 직전"이다.
001 의 container toolkit / KOPRI CA / DNS / netplan 작업은 이 단계가 끝난 다음부터.

## 1. 기존 보드: ASUS TUF X299 Mark 2 + i9-9900X — 화면이 안 나옴

넘겨받은 PC(이전 사용자가 쓰던 것)에서 시작.

- 첫 증상: "The system has POSTed in safe mode". RAM 이 2666 모듈인데 2133 으로 동작(XMP 꺼짐), RAM 4개 중 3개만 인식.
- 일반 부팅이면 화면이 까맣다. USB 설치 화면도 안 나옴. Boot Override 로 USB 부팅 → Ubuntu 설치는 됐지만
  설치 후 재부팅하면 다시 안 나옴. 모니터 전원을 껐다 켜서 DP 를 리셋하면 가끔 화면이 들어옴.
- 시도했지만 안 된 것:
  - GRUB `GRUB_TERMINAL=console` / `GRUB_GFXMODE=640x480` / `GRUB_GFXPAYLOAD_LINUX=text`
  - CSM + legacy, Fast Boot 끄기, Secure Boot("Other OS" 상태, off 불가)
  - 슬롯 1·2 바꿔 꽂기, 출력 케이블(DP-DP, DP-DVI-HDMI) 교체
- **BIOS 를 4301 로 올리자 BIOS 화면도 안 나오게 됨** → CMOS 리셋으로 복구. 업데이트 전에도 같은 증상이 있었음.
- 출력 전용으로 GTX 750 Ti 추가 → RTX 8000 전원을 빼고 GTX 750(HDMI)만 남겨도 증상이 같았다:
  콜드부트하면 화면이 없고, 강제 종료 후 POST fail 이 나야만 BIOS 화면이 보임.
  (Tool → Graphics Card Information → GPU Post 는 정보 화면이라 바꿔도 저장 안 됨.)
- 결론: GPU 나 OS 문제가 아니라 **보드/BIOS 의 PCIe·GOP 초기화 문제**. 보드 교체로 결정.

## 2. 보드/CPU 교체: Gigabyte X299 AORUS Gaming 3 Pro + i7-7820X (중고)

현재 서버 구성. BIOS 는 F1 그대로 (2026-12-07 DMI 로 확인: `X299 AORUS Gaming 3 Pro-CF`, `F1`).

- 배선 차이:
  - 전면 USB3: ASUS `U31G1_34` → Gigabyte `F_USB30`
  - CPU 보조전원: ASUS 는 8핀 + 4핀, 이 보드는 8핀(4+4) 소켓 하나
- 쿨러: 기존 Dark Rock Pro 4 재사용 (LGA2066 지원, 7820X 에는 번들 쿨러가 없음).
- 써멀 없이 처음 켰을 때 수십 초 간격 재부팅 반복 → 써멀을 바르고 다시 진행.
- RAM 1개일 때 DRAM LED 빨간불 = 슬롯 위치 문제. 28레인 CPU(7820X) 기준 매뉴얼 슬롯:
  - 1개: **DDR4_1D** (CPU 오른쪽 맨 아래)
  - 2개: **DDR4_2A + DDR4_1B** (왼쪽 위에서 두 번째 + 오른쪽 맨 아래)
- 새 보드에서는 콜드부트, POST, GOP 가 모두 정상.
  → 이전 보드 증상은 보드 쪽 문제였다는 판단이 굳어짐.

## 3. Ubuntu 24.04 + NVIDIA 드라이버

- 최소 설치라 `iw` / `iwlist` / `nmcli` 가 없음 → USB WLAN / USB 테더링으로 임시 인터넷 연결.
- `ubuntu-drivers` 로 드라이버 설치. 이때 GTX 750 Ti(`65:00.0`, 출력)와 RTX 8000(`17:00.0`)이 함께 꽂힌 상태.
- RTX 8000 이 `lspci` 에는 보이지만 `nvidia-smi` 에 안 잡힘:
  - `Failed to allocate NvKmsKapiDevice` (GPU 0x1700)
  - `DMAR: [DMA Write NO_PASID] Request device [17:00.0]` … `PTE Write access is not set`
  - **BIOS 에서 VT-d(Intel Virtualization Technology for Directed I/O) 끄기**로 해결
    → `nvidia-drm` 이 `17:00.0` 에서 초기화되고 `/dev/nvidia0,1` 생성, `nvidia-smi` 에 48GB 로 표시.
- RTX 8000 보조전원은 6+2핀.
- 콘솔이 가로로 늘어나 보이던 것은 GRUB 의 `nvidia-drm.modeset=0` 때문 (GTX 750 혼용 시절 넣은 값)
  → 빼서 native 해상도 복구.
- CUDA toolkit 은 설치하지 않기로 함. 컨테이너가 CUDA runtime 을 가지고 오므로 드라이버만 있으면 됨.

## 4. 원격 접속 / 도구

- Claude Code 설치가 KOPRI SSL 가로채기 때문에 실패 → 당시에는 `curl -k`, `NODE_TLS_REJECT_UNAUTHORIZED=0`,
  `install.sh --force` 로 우회. KOPRI CA 를 시스템 신뢰 저장소에 정식 등록한 것은 001.
- **SSH 포트 2022**:
  - Ubuntu 24.04 는 socket activation 방식이라 `sshd_config` 의 `Port` 가 아니라
    `ssh.socket` 의 `ListenStream` 을 바꿔야 함 → `systemctl daemon-reload && systemctl restart ssh.socket`.
  - `sshd` 가 PATH 에 없을 때는 `/usr/sbin/sshd -t` 로 설정 검사.
  - ufw 는 inactive.

## 5. 이후와의 연결

같은 대화 끝부분은 7월의 MCE / EngineCore 세그폴트 분석이다(devlog 039–041, P01).

- 결론: BIOS F1 → 최신으로 업데이트, 그리고 **i9-9900X(위 1번에서 쓰던 CPU)로 CPU 교체 테스트**.
- 둘 다 LGA2066 이라 이 보드에 그대로 꽂을 수 있음.
- 이것이 현재 "CPU 교체 예정"의 내용. 코어 4·5 offline 으로 증상은 멈춘 상태(041).
