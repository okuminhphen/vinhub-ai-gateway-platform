# ruff: noqa: E402
import json
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, "/app")
from psycopg.types.json import Jsonb

from src import db
from src.services.postgres_applications import PostgresApplicationStore

url = os.environ["DATABASE_URL"]
assert urlsplit(url).hostname == "postgres" and urlsplit(url).path == "/zero"
db.migrate(url)
store = PostgresApplicationStore(url)
cfg = json.loads(Path("/policy.json").read_text())
owner = store.add_user("owner@example.test", secrets.token_hex(32), "ai_engineer")
apps = [store.create_app(owner, "Bench " + str(i), None, allow_external_egress=True) for i in range(150)]
keys = [store.create_key(app, "Temporary")[1] for app in apps]
r = cfg["route"]
g = cfg["guard"]
with db.open_postgres(url) as c:
    catalog = [v["id"] for v in c.execute("select id from models where enabled order by id")]
    if catalog != cfg["models"]:
        c.execute("update models set enabled=(id=any(%s))", (cfg["models"],))
    assert [v["id"] for v in c.execute("select id from models where enabled order by id")] == cfg["models"]
    c.execute(
        "insert into routing_policies (id,name,created_by,created_at) values ('bench_route',%s,%s,now())",
        (r["name"], owner.id),
    )
    c.execute(
        "insert into routing_policy_versions (version,policy_id,seq,created_by,created_at,rules,constraints,snapshot_config,published_at) values ('policy_v45','bench_route',45,%s,now(),%s,%s,%s,now())",
        (owner.id, Jsonb(cfg["rules"]), Jsonb(cfg["constraints"]), Jsonb(r)),
    )
    c.execute(
        "insert into guardrail_policies (id,application_id,name,created_by,created_at) values ('bench_guard',null,%s,%s,now())",
        (g["name"], owner.id),
    )
    c.execute(
        "insert into guardrail_policy_versions (version,policy_id,seq,config_hash,snapshot_config,created_by,created_at,published_at) values ('gp_v2','bench_guard',2,%s,%s,%s,now(),now())",
        (g["config_hash"], Jsonb(g), owner.id),
    )
    for app in apps:
        c.execute("insert into f03_active_policy values (%s,%s,'policy_v45')", ("app:" + app.id, app.id))
        c.execute(
            "insert into guardrail_active_policy(application_id,policy_id,version) values (%s,'bench_guard','gp_v2')",
            (app.id,),
        )
os.umask(0o077)
Path("/out/session").write_text(json.dumps(keys))
Path("/out/allow").write_text(apps[0].id)
print("Created 150 isolated applications")
