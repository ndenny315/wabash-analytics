import sys
from pathlib import Path

# Let the tests import config.py and generate.py the same way the scripts do.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
