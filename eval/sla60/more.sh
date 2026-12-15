reload(){
 python3 - "$1" <<'PY'
from pathlib import Path
import sys,re
p=Path('src/nginx.conf')
template=Path('src/nginx.base').read_text()
if sys.argv[1]=='off':template=re.sub('limit_req zone=vh_chat burst=1500;','',template)
else:template=template.replace('burst=1500','burst='+sys.argv[1])
p.write_text(template)
PY
 dc exec -T nginx nginx -t >>B/reload.log 2>&1
 dc exec -T nginx nginx -s reload >>B/reload.log 2>&1
 sleep 2
 dc exec -T nginx nginx -T 2>/dev/null |grep -E 'limit_req|least_conn|keepalive' >> B/config.txt
}
for b in 1000 1500 2000 2500 3000 3500 4000;do
 reload "$b"
 wave "S$b" "$b" "$b" 0
done
read -r best rate < <(python3 src/select_rate.py)
echo chosen "$best" "$rate"
reload "$best"
for m in 125 175 250;do
 count=$((best*m/100))
 wave "O$m" "$count" "$count" 0
done
reload off
wave Saturation 6000 6000 100
reload 1500
wave Variable 304 304 0
wave Soak "$((rate*900))" 2500 "$rate"
