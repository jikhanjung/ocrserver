# 085 — codex 도판 작업 전부 실패: chatgpt.com 주소가 막힘, hosts 고정 주소 변경

2027-01-01

## 증상

PaperMeister(paleoserver) 쪽이 알려 왔다.

- 12-31 16:24 KST쯤: 평소 약 30초이던 panels 항목이 260~600초씩 걸리고 `session exceeded 600s` 가 나기 시작.
- 17:13 KST(08:13 UTC)부터: detect·link·panels 모두 `codex exit 1: workspace routing discovery timed out`, 시도마다 약 240초 뒤 실패. 새로 성공한 도판 작업이 없음.
- 작업자 10개는 살아 있고(0.3.28, 정지 없음), OCR·/tasks/review(Claude)·임베딩은 정상. status.openai.com 장애 공지 없음.

## 원인

이 서버에서 chatgpt.com 의 IPv4 주소 두 개(104.18.32.47, 172.64.155.209)로 TCP 연결이 열리지 않았다(443·80 모두, SYN 에 답 없음). ChatGPT 로 로그인한 codex 는 chatgpt.com 으로 요청한다.

- 바로 옆 Cloudflare 주소(104.18.33.47, 104.18.31.47, 104.18.32.46·48, 172.64.155.208), api.openai.com, auth.openai.com, cdn.oaistatic.com, claude.ai 는 된다.
- 경로(기본 게이트웨이)는 막힌 주소와 되는 주소가 같다. 서버 바깥(기관 방화벽이나 그 너머)에서 그 두 주소만 막힌 것으로 본다. 정확한 원인은 모른다.
- codex 0.167.2(11-12 설치), `codex login status` = "Logged in using ChatGPT": 바뀐 것 없음.
- `/etc/hosts` 에 `104.18.32.47 chatgpt.com` 이 고정돼 있었다(11-12, 이유는 기록 없음). 그래서 이 서버는 막힌 그 주소로만 갔다. 고정을 지워도 DNS 가 주는 두 주소가 모두 막혀 소용없다.

## 우회

`curl --resolve chatgpt.com:443:104.18.33.47 https://chatgpt.com/backend-api/codex/responses` → 405, `allow: POST`, `x-openai-proxy-wasm` 헤더: 다른 Cloudflare 주소로도 chatgpt.com 이 정상 응답한다.

사용자가 hosts 의 고정 주소를 바꿨다(2027-01-01 11:40:56 UTC):

```
sudo sed -i 's/^104\.18\.32\.47 chatgpt\.com$/104.18.33.47 chatgpt.com/' /etc/hosts
```

확인: chatgpt.com 0.17초 응답, `codex exec` 한 번 정상, 바꾼 뒤 처음 끝난 도판 작업 성공(11:41:30, 152초). 작업자는 재시작하지 않았다(codex 가 실행마다 주소를 찾는다). PaperMeister 에 알림.

## 남은 것

- 임시방편이다. 이 주소도 막히거나 chatgpt.com 이 다른 주소로 옮기면 다시 끊긴다. 같은 오류가 다시 나면 고정 주소와 이웃 주소를 `timeout 6 bash -c "</dev/tcp/<주소>/443"` 로 보고, 되는 주소를 `curl --resolve` 로 확인한 뒤 hosts 를 바꾼다.
- 기관 방화벽이 막은 것인지는 정보전산 쪽에 물어봐야 안다.
- 장애 동안(12-31 08:13 UTC ~ 01-01 11:41 UTC) 실패한 도판 작업은 PaperMeister 쪽에서 다시 낸다.
