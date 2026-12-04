# 060 LLM 상위 모델 검토 → 결론: Qwen3-32B-AWQ 유지, Qwen3.5 는 GPU 교체(RTX A6000) 후

검토만 함, 코드/배포 변경 없음 (2026-12-04).

## 현재 LLM

- `ocrserver-llm-1`, 이미지 `honestjung/vllm-openai:0.20.2-p1` (vLLM 0.20.2)
- 모델 `Qwen/Qwen3-32B-AWQ` (dense 32B, AWQ int4), served-model-name `qwen`
- `max_model_len` 16384 (`.env LLM_MAX_MODEL_LEN`), GPU 1 에서 `LLM_GPU_UTIL` 0.60 (devlog 045)

## 더 큰 모델로 바꿀 수 있나

제약:
- RTX 8000 은 장당 48GB, Turing sm_75 → bf16/FP8 없음, 실질적으로 int4 만 가능.
- GPU 1 은 LLM 과 배치 작업(FigEx, dolfinserver2, figsplit)이 함께 쓴다.
- Qwen3 dense 는 32B 가 최대 → 이미 Qwen3 dense 의 상한을 쓰는 중.

| 후보 | 판단 |
|---|---|
| Llama-3.3-70B / Qwen2.5-72B AWQ (~37–40GB) | 1장에 겨우 들어가지만 GPU 1 전체 점유, KV 여유 없음, ~9–10 tok/s 추정(현재 20.2). **구세대라 쓸 이유 없음 (사용자 판단).** |
| 70B 를 두 GPU 에 TP=2 | OCR 완전 중단 → LLM 전용 모드에서만 가능. 기각. |
| Qwen3.5 27B dense / 35B-A3B | 2026-06-24 실측(devlog 036): 27B 는 1장 OOM, TP=2 는 12.85 tok/s. 35B-A3B 는 ~15 tok/s, 콜드스타트 ~11분, 6건 중 1건 HTTP 500. |
| Qwen3-235B-A22B | int4 ~120GB, 두 장 합쳐도(96GB) 안 들어감. |

결론: 이 하드웨어에서는 **Qwen3-32B-AWQ 유지**. 실제 트래픽은 거의 OCR 첫 페이지 서지 메타추출이라
14B 로도 이미 정확함. 큰 모델 이득은 어려운 요약/챗 정도.

## Qwen3.5 를 쓰기 위한 최소 GPU

병목은 VRAM 보다 아키텍처. Qwen3.5 의 GDN 레이어(FLA Triton), FlashAttention 2, FlashInfer, Marlin int4
커널이 모두 sm_80+ 기준이라 Turing 에선 폴백 경로로 느리고 불안정함 → **최소 Ampere (sm_80/86)**.
FP8 은 Ada(sm_89)부터.

| GPU | VRAM | 아키텍처 | 비고 |
|---|---|---|---|
| RTX 3090 | 24GB | Ampere | 35B-A3B int4 겨우. 3슬롯 소비자용, 섀시 문제 |
| RTX 5090 | 32GB | Blackwell | 섀시/전력 문제 |
| **RTX A6000** | 48GB | Ampere | RTX 8000 자리에 그대로 교체 가능 (2슬롯 블로워, 300W, NVLink) |
| RTX 6000 Ada / L40S | 48GB | Ada | FP8 가능, NVLink 없음 |
| RTX PRO 6000 Blackwell Max-Q | 96GB | Blackwell | 122B-A10B int4 까지, 2슬롯 300W |

슬롯/전력/모델 크기는 지식 기반 값으로 실측 아님. 구매 전 재확인 필요.

가격 (사용자 조사, 2026-12-04): RTX A6000 ≈ 700만원, RTX PRO 6000 ≈ 2600만원(신품, 중고 드묾).
→ **A6000 확보가 현실적** (구매 결정은 아직 아님).

## A6000 들어오면

- 구매 체크:
  - "RTX A6000"(Ampere 48GB) 맞는지 확인. RTX 6000 Ada, Quadro RTX 6000(Turing 24GB)과 혼동 주의.
  - 전원이 **8핀 CPU(EPS)** 1개라 PCIe→EPS 젠더가 필요.
  - 채굴/렌탈 이력 확인, 받으면 부하 테스트 + `nvidia-smi -q -d ECC`.
- 배치: A6000 = LLM 레인(현재 GPU 1 자리), chandra 는 RTX 8000. 서로 다른 모델이라 NVLink 브리지는 없어지지만,
  지금도 TP=2 를 쓰지 않으니 손해 없음. 현재 드라이버로 Turing + Ampere 혼용 가능.
- 검증: Qwen3.5-27B int4 를 언어모델만(`--language-model-only` 등, 비전 타워 제외) 올려서 32B-AWQ 와 비교.
  6월의 6개 프롬프트 세트로 속도·품질·콜드스타트를 측정. 27B 1장 OOM 은 fp16 비전 타워/GDN 때문이었고,
  이건 Ampere 에서도 크기가 같으므로 이 옵션 검증이 핵심.
