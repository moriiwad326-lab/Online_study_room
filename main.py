"""Web アプリ（web/main.py）を起動する入口。

本体は web/ にある。本番の systemd（onsta.service）がリポジトリ直下の `main.py` を起動するので、
その起動コマンドを変えずに済むように残してある。引数はそのまま web/main.py に渡る。
"""

import runpy
import sys
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent / "web"

if __name__ == "__main__":
    sys.path.insert(0, str(WEB_DIR))
    runpy.run_path(str(WEB_DIR / "main.py"), run_name="__main__")
