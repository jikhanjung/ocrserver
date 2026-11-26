# 057 llm GPU selectable: `LLM_GPU` (.env), Qwen on GPU 0

- User request (2026-11-26): stop chandra-a and run Qwen on GPU 0, and make the config able to do that.
  GPU 1 was held by a long notavela training run (L2, 45 GB), so the usual `llm` slot (GPU 1) had no room for
  Qwen3-32B-AWQ (~29 GB at util 0.60).
- `docker-compose.yml` llm: `device_ids: ['${LLM_GPU:-1}']`. Default unchanged (GPU 1); `.env LLM_GPU=0` puts it on
  GPU 0. The wrapper's `llm_gpus` parse counts `device_ids` entries, still 1.
- `mode-llm.sh`: with `LLM_GPU=0` it stops chandra-a (GPU 0 is its slot) instead of starting it. That leaves OCR at 0,
  so it refuses without `--allow-no-ocr` — the `/api/mode` toggle (no option) keeps the devlog 053 refusal. Log lines
  name `GPU ${LLM_GPU}`.
- `mode-ocr.sh` unchanged: it stops llm first, then starts chandra-a on a now-free GPU 0, so it works from either
  shape.
- Deployed: compose + mode-llm.sh copied to /srv/ocrserver, `.env LLM_GPU=0`, `./mode-llm.sh --allow-no-ocr`.
- To go back: set `LLM_GPU=1` (or delete the line) once GPU 1 is free, then `./mode-llm.sh` (chandra-a on GPU 0 +
  Qwen on GPU 1) or `./mode-ocr.sh`.
