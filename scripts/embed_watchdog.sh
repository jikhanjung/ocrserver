#!/bin/sh
# embed 감시 (devlog 080): healthcheck 가 실제 임베딩 요청으로 3번 연속 실패해 unhealthy 가 되면 재시작한다.
# 12-25: 엔진이 멈춘 채 /health 만 200 을 내며 GPU 1 을 3시간 반 붙잡아 review 가 느려졌다. Docker 는 unhealthy 를 스스로 재시작하지 않는다.
# 사용자 crontab: */2 * * * * /srv/ocrserver/embed-watchdog.sh >> /srv/ocrserver/data/embed-watchdog.log 2>&1
C=ocrserver-embed-1
st=$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "$C" 2>/dev/null) || exit 0
[ "$st" = "running unhealthy" ] || exit 0   # 멈춰 둔 것(stopped)이나 시작 중(starting)은 건드리지 않는다
echo "$(date -u +%FT%TZ) $C unhealthy -> restart"
docker inspect -f '{{range .State.Health.Log}}{{.End}} exit={{.ExitCode}} {{.Output}}{{"\n"}}{{end}}' "$C" | tail -3 | cut -c1-200
docker restart -t 30 "$C" >/dev/null && echo "$(date -u +%FT%TZ) restarted"
