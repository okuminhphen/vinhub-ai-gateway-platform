set -euo pipefail
cd /tmp/vhsla15
mode=$1
dc(){ sudo docker compose -p vhzero-sla -f "src/$mode.yml" --project-directory "$PWD" "$@" </dev/null; }
grep -q measured "$mode.log"
dc exec -T db psql -U postgres -d zero -Atc "select id,latency_ms,actual_model_id,fallback_used,cost_usd,cache,status,routing_decision->'decision'->>'source',substring(routing_decision::text from 'unavailable .([a-zA-Z_]+)'),(select count(*) from request_attempts a where a.request_id=requests.id) from requests order by id" >"$mode/db.txt"
if [ "$mode" = B ];then
 dc exec -T redis redis-cli XLEN vinhub:f04:traces >B/stream.txt
 dc exec -T redis redis-cli XPENDING vinhub:f04:traces postgres |head -1 >>B/stream.txt
fi
sudo docker events --since "$(awk '/^start /{print $3;exit}' "$mode.log")" --until "$(date +%s)" --filter type=container --filter event=oom --filter label=com.docker.compose.project=vhzero-sla --format '{{json .}}' >"$mode/oom.jsonl"
sudo docker inspect -f '{{.Name}} {{.RestartCount}} {{.State.OOMKilled}} {{.State.Status}}' $(dc ps -aq) >"$mode/states"
wc -l "$mode/db.txt" data/{mock,end}.jsonl "$mode/oom.jsonl"
test ! -e data/blocked
cp data/*.json data/*.time data/*.jsonl.gz data/{mock,end}.jsonl "$mode/"
if [ "$mode" = B ];then cp data/timing.log data/pool B/;fi
dc down -v --remove-orphans >"$mode/down.log" 2>&1
while read -r v;do if test -n "$v" && sudo docker volume inspect "$v" >/dev/null 2>&1;then exit 7;fi;done <"$mode/volumes"
test "$(realpath data)" = /tmp/vhsla15/data
sudo rm -r --one-file-system /tmp/vhsla15/data
echo cleaned