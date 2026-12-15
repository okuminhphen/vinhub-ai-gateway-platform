"""Run as EC2 owner inside a fresh /tmp/vhpar directory. Never log live environment values."""

import base64
import hashlib
import json
import os
import secrets
import subprocess as sp
from pathlib import Path

os.umask(0o077)


def inspect(name):
    return json.loads(sp.check_output(["sudo", "docker", "inspect", "smartroute-" + name]))[0]


def env(v):
    return dict(x.split("=", 1) for x in v["Config"]["Env"])


backs = [inspect("backend-" + str(i)) for i in range(11, 15)]
prod = env(backs[0])
assert all(b["Image"] == backs[0]["Image"] and env(b) == prod for b in backs)
assert prod.get("GATEWAY_RATE_LIMIT_PER_MINUTE", "60") == "60"
assert prod["ROUTER_URL"].rstrip("/") == "http://10.200.0.2:8090"
root = Path.home() / "smartroute/nginx"
db = inspect("postgres-1")
rd = inspect("redis-1")
edge = inspect("public-proxy-1")
assert inspect("proxy-1")["Image"] == edge["Image"]
assert "pass" not in " ".join(rd["Config"]["Cmd"])
for x in [backs[0], db, rd, edge]:
    assert (
        sp.check_output(
            ["sudo", "docker", "image", "inspect", x["Config"]["Image"], "--format", "{{.Id}}"], text=True
        ).strip()
        == x["Image"]
    )
# Refuse unknown configuration before generating a temporary compose file.
known = set(
    """APP_ENV APP_NAME AUTH_ADMIN_EMAIL AUTH_ADMIN_PASSWORD AUTH_SECRET CORS_ORIGINS DATABASE_POOL_MAX_SIZE DATABASE_POOL_MIN_SIZE DATABASE_URL EC2_ACME_WEBROOT EC2_BACKEND_IMAGE EC2_CERT_DIR EC2_FRONTEND_IMAGE EC2_FRONTEND_PUBLIC_IMAGE EC2_PROXY_BIND_HOST F01_ATTEMPT_TIMEOUT_MS F01_CLASSIFIER_DETECT_INJECTION F01_EXTERNAL_EGRESS_APP_IDS F01_GENERATOR_REASONING_EFFORT F01_MAX_OUTPUT_TOKENS F01_REQUEST_TIMEOUT_MS F02_DEFAULT_EXTERNAL_EGRESS GATEWAY_PUBLIC_BASE_URL GPG_KEY JEV_BASE_URL JEV_MAX_CHOICES JEV_MAX_RETRIES JEV_MODEL JEV_PROVIDER JEV_TIMEOUT_MS LANG LITELLM_LOCAL_MODEL_COST_MAP LIVE_DEMO_ENABLED MODEL_CLASSIFY OBSERVABILITY_METRICS_CACHE_TTL_S OBSERVABILITY_STATEMENT_TIMEOUT_S OPENAI_API_KEY P135_DOMAIN PATH POLICY_CACHE_TTL_S POLICY_STALE_MAX_S POSTGRES_DB POSTGRES_PASSWORD POSTGRES_USER PROVIDER_CREDENTIAL_ENCRYPTION_KEY PYTHON_SHA256 PYTHON_VERSION REDIS_URL ROUTER_DEFAULT_MODEL ROUTER_TIMEOUT_MS ROUTER_TIMEOUT_SECONDS ROUTER_URL TRACE_ASYNC_ENABLED TRACE_FLUSH_BATCH_SIZE TRACE_FLUSH_INTERVAL_S TRACE_SPOOL_PATH TYPESAFE_API_KEY GATEWAY_RATE_LIMIT_PER_MINUTE""".split()
)
if set(prod) - known or Path.cwd() != Path("/tmp/vhpar") or Path("compose.json").exists():
    raise RuntimeError("Review changed environment or occupied measurement directory")
new = prod.copy()
for k in new:
    if k != "GPG_KEY" and any(
        term in k for term in ("PASSWORD", "SECRET", "ACCESS_TOKEN", "_KEY", "EGRESS_APP_IDS", "ADMIN_EMAIL")
    ):
        new[k] = secrets.token_hex(32) if new[k] else ""
new["AUTH_ADMIN_EMAIL"] = "admin@example.test"
new["PROVIDER_CREDENTIAL_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
new["F01_EXTERNAL_EGRESS_APP_IDS"] = ""
new["POSTGRES_DB"] = "zero"
new["DATABASE_URL"] = "postgresql://" + new["POSTGRES_USER"] + ":" + new["POSTGRES_PASSWORD"] + "@postgres/zero"
new["REDIS_URL"] = "redis://redis:6379/0"
diff = sorted(k for k in prod if new[k] != prod[k])
os.mkdir("data", 0o755)
sp.run(["sudo", "chown", "1000", "data"], check=True)
sql = """BEGIN READ ONLY;
SELECT json_build_object('route',v.snapshot_config,'rules',v.rules,'constraints',v.constraints,'guard',g.snapshot_config,
'models',(SELECT json_agg(id order by id) FROM models WHERE enabled))
FROM routing_policy_versions v CROSS JOIN guardrail_policy_versions g
WHERE v.version='policy_v45' AND g.version='gp_v2';ROLLBACK;"""
raw = sp.check_output(
    [
        "sudo",
        "docker",
        "exec",
        "-i",
        "smartroute-postgres-1",
        "sh",
        "-c",
        'psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
    ],
    input=sql.encode(),
)
cfg = json.loads(raw)
assert len(cfg["models"]) == 11
Path("policy.json").write_bytes(raw)
os.chmod("policy.json", 0o644)
source = {
    "internal": "internal.conf",
    "public": "public-https.conf.template",
    "main": "nginx.conf",
    "http": "public-http.conf.template",
}
hashes = {}
for k, n in source.items():
    v = (root / n).read_text()
    hashes[k] = hashlib.sha256(v.encode()).hexdigest()
    if k == "main":
        v = v.replace(
            "access_log  /var/log/nginx/access.log  main;",
            """log_format measured '$http_x_case $http_x_index $status $request_time $upstream_response_time $limit_req_status';
    access_log /var/log/nginx/access.log measured;""",
        )
    Path(k + ".base").write_text(v)
    Path(k + ".conf").write_text(v)
domain = "c5-app-t135.vinhub.duckdns.org"
sp.run(
    [
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        "tls.key",
        "-out",
        "tls.crt",
        "-days",
        "1",
        "-subj",
        "/CN=" + domain,
        "-addext",
        "subjectAltName=DNS:" + domain,
    ],
    check=True,
    stderr=sp.DEVNULL,
)


def service(info, **options):
    return dict(image=info["Config"]["Image"], pull_policy="never", **options)


services = dict(
    postgres=service(
        db,
        environment={k: new[k] for k in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")},
        command=db["Config"]["Cmd"],
    ),
    redis=service(rd, command=rd["Config"]["Cmd"]),
    backend=service(
        backs[0],
        environment={k: v.replace("$", "$$") for k, v in new.items()},
        scale=4,
        command="python /bench/entry.py",
        volumes=["./src:/bench:ro", "./data:/out", "./policy.json:/policy.json:ro", "spool:/app/data/spool"],
    ),
)
for k in ("public", "internal"):
    mounts = [
        "./main.conf:/etc/nginx/nginx.conf:ro",
        "./" + k + ".conf:/etc/nginx/conf.d/default.conf:ro",
        "./" + k + ".log:/var/log/nginx/access.log",
    ]
    Path(k + ".log").touch()
    extra = {}
    if k == "public":
        dest = "/etc/letsencrypt/live/" + domain
        mounts += [
            "./tls.crt:" + dest + "/fullchain.pem:ro",
            "./tls.key:" + dest + "/privkey.pem:ro",
            "./http.conf:/etc/nginx/conf.d/http.conf:ro",
        ]
        extra["ports"] = ["10.200.0.1:8443:443"]
    services[k] = service(
        edge, volumes=mounts, extra_hosts=["frontend:127.0.0.1", "frontend-public:127.0.0.1"], **extra
    )
Path("compose.json").write_text(json.dumps(dict(name="vhpar", services=services, volumes={"spool": {}})))
audit = dict(
    diff=diff,
    keys=len(prod),
    digest=backs[0]["Image"],
    nginx=hashes,
    policy=[cfg[k]["config_hash"] for k in ["route", "guard"]],
    postgres=db["Config"]["Cmd"],
    redis=rd["Config"]["Cmd"],
)
Path("parity.json").write_text(json.dumps(audit))
print(diff)
