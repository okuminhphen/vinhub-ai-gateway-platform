import json
import os
import secrets
from pathlib import Path

from src import db
from src.services.postgres_applications import PostgresApplicationStore

url = os.environ["DATABASE_URL"]
assert url == "postgresql://postgres@db/zero"
db.migrate(url)
store = PostgresApplicationStore(url)
owner = store.add_user("synthetic@example.test", secrets.token_hex(24), "ai_engineer")
app = store.create_app(owner, "Zero benchmark", None, allow_external_egress=True)
_, key = store.create_key(app, "Temporary")
os.umask(0o077)
Path("/out/session").write_text(json.dumps([app.id, key, secrets.token_hex(40)]))
print("seed ok")
