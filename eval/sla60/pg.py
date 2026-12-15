import os
import time
from pathlib import Path

import psycopg
from redis import Redis

r = Redis.from_url(os.environ["REDIS_URL"])
with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
    while True:
        a, i, total = c.execute(
            "select count(*) filter(where state='active'),count(*) filter(where state='idle'),count(*) from pg_stat_activity where datname='zero' and pid<>pg_backend_pid()"
        ).fetchone()
        spool = 0
        for f in Path("/app/data/spool").glob("trace_spool.*"):
            if f.suffix in (".pending", ".jsonl"):
                try:
                    with f.open("rb") as stream:
                        spool += sum(1 for _ in stream)
                except FileNotFoundError:
                    pass
        print(time.time(), a, i, total, r.xlen("vinhub:f04:traces"), spool, flush=True)
        time.sleep(0.5)
