"""암호화된 동작 기록(data/logs/actions-*.jsonl)을 풀어 보여 준다. 같은 Windows 사용자 계정에서만 풀린다.

  python scripts/read_actions.py                 # 오늘 기록
  python scripts/read_actions.py 20261215       # 그날 기록
  python scripts/read_actions.py 경로.jsonl
"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from easywinwork.automation.safety import LOG_DIR, read_action_log  # noqa: E402

arg = sys.argv[1] if len(sys.argv) > 1 else dt.date.today().strftime("%Y%m%d")
path = Path(arg) if arg.endswith(".jsonl") else LOG_DIR / ("actions-%s.jsonl" % arg)
if not path.is_file():
    sys.exit("기록 파일이 없습니다: %s" % path)
for rec in read_action_log(path):
    print(json.dumps(rec, ensure_ascii=False))
