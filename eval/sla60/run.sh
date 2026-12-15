set -euo pipefail
cd /tmp/vhsla15
mode=$1
dc(){ sudo docker compose -p vhzero-sla -f "src/$mode.yml" --project-directory "$PWD" "$@" </dev/null; }
ok(){ test ! -e stop && sudo systemctl is-active --quiet vhsla15health; }
ok || exit 2
mkdir "$mode" data
sudo chown 1000 data
dc up -d db redis driver >"$mode/init.log" 2>&1
until dc exec -T db pg_isready -U postgres -d zero; do sleep 1; done
sudo docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}}{{end}}{{end}}' vhzero-sla-db-1 vhzero-sla-redis-1 > "$mode/volumes"
dc exec -T driver python /bench/seed.py >>"$mode/init.log" 2>&1
dc up -d >>"$mode/init.log" 2>&1
ready(){
 for _ in {1..75};do
   ok || exit 2
   if dc exec -T driver python -c 'import os,httpx;assert httpx.get("http://backend:8000/ready" if os.environ["ROUTER_URL"].endswith("8091") else "http://nginx/ready",timeout=3).status_code==200' 2>/dev/null;then return 0;fi
   sleep 1
 done
 return 1
}
ready
if [ "$mode" = B ];then
 dc up -d --wait --wait-timeout 75 >>"$mode/init.log" 2>&1
 dc exec -T nginx nginx -T 2>/dev/null |grep -E 'least_conn|keepalive 128|limit_req' > B/config.txt
fi
dc exec -T driver python /bench/policy.py >>"$mode/init.log" 2>&1
dc exec -T db psql -U postgres -d zero -Atc 'show shared_buffers;show work_mem;show wal_buffers;show max_connections' > "$mode/postgres.txt"
sudo docker exec vhzero-sla-driver-1 python /bench/pg.py >"$mode/pg.txt" 2>/dev/null &
sleep 1
wave(){
  ok || exit 2
  curl -fsS --max-time 3 https://c5-app-t135.vinhub.duckdns.org/health >/dev/null
  id=$1
  echo start "$id" $(date +%s)
  dc exec -T driver python /bench/load.py "$@" > "$mode/$id.log" 2>&1
  ok || exit 2
  echo client "$id" $(date +%s)
  accepted=$(python3 -c "import json;print(json.load(open('data/$id.json'))['accepted'])")
  # Nginx can finish a 502 before the Gateway emits a trace. Keep that error in all client counts.
  if [ "$mode" = B ];then
    edge=$(awk -v k="$id" '$1==k && $3==502 {n++}END{print n+0}' data/timing.log)
    accepted=$((accepted-edge))
  fi
  for i in {1..480};do
   ok || exit 2
   donecount=$(grep -c "\"$id\"" data/end.jsonl || true)
   if [ "$donecount" -ge "$accepted" ];then break;fi
   sleep 1
  done
  echo drain "$id" "$donecount" $(date +%s)
  if [ "$mode" = B ];then
   sudo docker logs vhzero-sla-nginx-1 2>&1 |awk '/limiting requests, excess/{n++}END{print n+0}' >>B/nginx.txt
  fi
}
for n in 100 500 1000 1500 2000 5000;do
 if [ "$mode" = A ] && [ "$n" != 100 ];then
   sudo docker restart -t 30 vhzero-sla-backend-1 >/dev/null
   ready
 fi
 sudo docker inspect -f '{{.Name}} {{.Config.Image}} {{.State.StartedAt}} {{.State.OOMKilled}}' $(dc ps -q backend) >> "$mode/backends.txt"
 wave "$mode$n" "$n" "$n" 0
done
if [ "$mode" = B ];then source src/more.sh;fi
echo measured
