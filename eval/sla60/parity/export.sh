set -euo pipefail
cd /tmp/vhpar
test ! -e data/blocked
test ! -e stop
sudo docker exec -i vhpar-postgres-1 sh -c 'psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d zero' >db.txt <<'SQL'
select id,latency_ms,fallback_used,cache,status,coalesce(routing_decision->'decision'->>'source',''),substring(routing_decision::text from 'unavailable .([a-zA-Z_]+)'),pii_masked_count,policy_version_id,error_code,(select count(*) from request_attempts a where a.request_id=requests.id) from requests order by id;
SQL
sudo docker exec vhpar-redis-1 redis-cli XLEN vinhub:f04:traces >stream.txt
sudo docker inspect -f '{{.Name}} {{.RestartCount}} {{.State.OOMKilled}}' $(sudo docker ps -aq --filter label=com.docker.compose.project=vhpar) >states
mkdir -p evidence
cp data/{mock,end}.jsonl data/pool public.log internal.log db.txt pg.txt parity.json host.jsonl stream.txt states cases evidence/
tar czf ec.tgz -C evidence .
sha256sum ec.tgz
