"""Only change the mounted copies in the isolated stack."""

import subprocess as sp
import sys
from pathlib import Path

burst, rate, chain = map(int, sys.argv[1:])
assert Path.cwd() == Path("/tmp/vhpar") and not Path("stop").exists()
assert burst in [800, 1000, 1500, 2000] and rate in [70, 80, 90] and chain in (0, 1)
for name in ("internal", "public"):
    s = Path(name + ".base").read_text()
    assert s.count("burst=1500;") == s.count("rate=80r/s;") == 1
    s = s.replace("burst=1500;", f"burst={burst};").replace("rate=80r/s;", f"rate={rate}r/s;")
    if chain and name == "public":
        assert "server backend:8000 resolve;" in s
        s = s.replace("server backend:8000 resolve;", "server internal:80 resolve;")
    Path(name + ".conf").write_text(s)
    for args in [["-t"], ["-s", "reload"]]:
        sp.run(["sudo", "docker", "exec", "vhpar-" + name + "-1", "nginx", *args], check=True)
