#!/bin/sh
# Tỷ lệ request /v1 do Gateway Go phục vụ. Chạy trên máy chủ, trong thư mục chứa các file Compose:
#
#   sudo ./go-share.sh             xem tỷ lệ hiện tại
#   sudo ./go-share.sh 25          đưa 25% request /v1 sang Go. 0 là về hết Python
#   sudo ./go-share.sh report 1h   số request và lỗi của từng Gateway trong 1 giờ qua
#
# Request đang chạy không bị ngắt khi đổi tỷ lệ.
set -eu
cd "$(dirname "$0")"
share=nginx/gateway/share.conf
project=${COMPOSE_PROJECT_NAME:-smartroute}

proxies() {
  for service in proxy public-proxy; do
    docker ps -q --filter "label=com.docker.compose.project=$project" --filter "label=com.docker.compose.service=$service"
  done
}

current() {
  sed -n 's/.*{ \([0-9]*\)% go;.*/\1/p; s/.*{ \* go; }.*/100/p; s/.*{ \* python; }.*/0/p' "$share"
}

write() {
  case $1 in
    0) rule='* python;' ;;
    100) rule='* go;' ;;
    *) rule="$1% go; * python;" ;;
  esac
  printf '# Do go-share.sh ghi. Đổi tỷ lệ bằng lệnh đó, không sửa tay.\nsplit_clients $request_id $v1_gateway { %s }\n' "$rule" > "$share"
}

fail() { echo "$1" >&2; exit 1; }

report() {
  for id in $running; do docker logs --since "$1" "$id" 2>/dev/null; done | awk '
    match($0, / gateway=(go|python) status=[0-9]+ /) {
      split(substr($0, RSTART + 1, RLENGTH - 2), field, /[ =]/)
      # Tính cho Gateway đã trả lời, là địa chỉ cuối trong upstream. Go nghe cổng 8100, Python nghe cổng 8000.
      name = field[2]; status = field[4]
      if (name == "go" && $0 ~ /:8000"$/) { name = "python"; moved++ }
      total[name]++
      if (status >= 500) errors[name]++; else if (status >= 400) refused[name]++
    }
    END {
      printf "%-8s %10s %10s %10s %10s\n", "gateway", "request", "4xx", "5xx", "5xx (%)"
      split("python go", names, " ")
      for (i = 1; i <= 2; i++) {
        name = names[i]
        printf "%-8s %10d %10d %10d %10.2f\n", name, total[name], refused[name], errors[name], total[name] ? errors[name] * 100 / total[name] : 0
      }
      printf "Chia cho Go nhưng Python trả lời vì không kết nối được Go: %d\n", moved
    }'
}

[ $# -gt 0 ] || { echo "Go đang nhận $(current)% request /v1"; exit 0; }
running=$(proxies)
[ -n "$running" ] || fail "Không thấy container proxy nào của project $project"
if [ "$1" = report ]; then report "${2:-1h}"; exit 0; fi

case $1 in '' | *[!0-9]* | ????*) fail "Tỷ lệ phải là số nguyên từ 0 đến 100" ;; esac
wanted=$(expr "$1" + 0) || true # bỏ số 0 ở đầu
[ "$wanted" -le 100 ] || fail "Tỷ lệ phải là số nguyên từ 0 đến 100"

before=$(cat "$share")
write "$wanted"
for id in $running; do
  if ! docker exec "$id" nginx -t -q; then
    printf '%s\n' "$before" > "$share"
    fail "Nginx từ chối cấu hình mới. Đã giữ nguyên tỷ lệ cũ: $(current)%"
  fi
done
for id in $running; do docker exec "$id" nginx -s reload 2>/dev/null; done
echo "Go nhận $wanted% request /v1"
