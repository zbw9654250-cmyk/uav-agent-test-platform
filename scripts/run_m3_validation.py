from pathlib import Path
import runpy

root = Path(__file__).resolve().parents[1]
runpy.run_path(str(root / 'agent' / 'm3_validate.py'), run_name='__main__')
