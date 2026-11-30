"""Run local backend checks, optionally adding frontend fixtures and build.

No installation or application listener is started by this helper.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web", action="store_true", help="also run installed frontend tests/build")
    args = parser.parse_args()
    env = dict(os.environ)
    for key in ("DATABASE_URL", "TMO_QBO_CONNECTION", "TMO_SYNTHETIC_DB_SOCKET"):
        env.pop(key, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TMO_SYNTHETIC_PREVIEW"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(str(ROOT / p) for p in ("apps/api", "packages/domain"))
    commands = [([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"], ROOT)]
    if args.web:
        npm = shutil.which("npm")
        if npm is None or not (ROOT / "apps/web/node_modules").is_dir():
            parser.error("frontend checks require Node/npm and locally installed web dependencies")
        commands.extend([([npm, "test"], ROOT / "apps/web"),
                         ([npm, "run", "build"], ROOT / "apps/web")])
    for command, cwd in commands:
        result = subprocess.run(command, cwd=cwd, env=env, timeout=180)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
