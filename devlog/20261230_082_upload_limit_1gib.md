# 082 — PDF 업로드 상한 500 MB → 1 GiB

2026-12-30. PaperMeister 서버 0.33.7 이 1,024 MiB 까지의 PDF 를 받게 되어, 그쪽 요청으로 ocrserver 도 1 GiB PDF 를 받게 했다. 코드는 바뀌지 않았다.

## 바꾼 것

- nginx (`nginx.llm.conf`, `nginx.ocr.conf`): `/ocr`, `/pdfs`, `/tasks` 의 `client_max_body_size` 500m → 1100m. multipart 라 본문이 파일보다 조금 크다(PaperMeister 는 1040m 까지 보냄).
- `/ocr` 의 `proxy_read_timeout` 30 → 120초. `/ocr` 은 업로드를 다 받은 뒤 해시·쪽 수 세기·HDD 쓰기를 마치고 답한다. 1 GiB 면 10~20초로 짐작했다(재 보지 않음). 30초를 넘으면 nginx 가 504 대신 "재시작 중" 페이지를 돌려준다.
  `/pdfs`·`/tasks` 는 그대로 300초.
- compose: wrapper 에 `REVIEW_MAX_UPLOAD_MB: "${REVIEW_MAX_UPLOAD_MB:-1100}"`. `/tasks/review` 의 파일 필드 상한이고, 코드 기본값은 512 다. `/ocr`·`/pdfs` 는 wrapper 쪽 상한이 없다.
- 문서: `docs/WRAPPER_API.md`, `docs/ENDPOINTS.md` 의 상한.

## 배포·확인

- nginx: `cp` 로 덮어쓰고(같은 inode) `nginx -t` → `nginx -s reload`. 중단 없음.
  `Content-Length` 만 선언한 요청으로 확인: 1,200 MiB → 413, 700 MiB → wrapper 까지 가서 422(빈 폼).
- wrapper: 01:17:52–01:18:09 UTC 에 `up -d --no-deps wrapper` 로 다시 만들었다(약 15초). 진행 중이던 OCR 2건은 `[resume]` 으로 이어서 돌았다.
  컨테이너 안 `REVIEW_MAX_UPLOAD_MB=1100`.

## 남는 것

- 세 경로 모두 업로드 전체를 메모리로 읽는다. `/ocr` 은 작업이 끝날 때까지 PDF 를 메모리에 둔다(1 GiB 작업 하나에 RAM 1~2 GB). 이 서버(가용 ~78 GB)에는 문제없지만, 1 GiB 파일 여러 개를 한꺼번에 보내지 않도록 PaperMeister 에 알렸다(그쪽은 문서 두 편씩 보낸다).
- 임시 사본은 nginx·wrapper 컨테이너 안(시스템 디스크, 여유 138 GB), 저장은 HDD(devlog 081).
- 실제 1 GiB 파일은 아직 받아 보지 않았다. PaperMeister 쪽 `/ocr` 대기 60초는 120초로 늘리길 권했다. 그쪽 상한(`PMSERVER_OCR_MAX_MB=500`)을 올리는 것은 그쪽 사용자가 정한다.
