import sys
from pathlib import Path

# The DAG folder is on Airflow's import path; put it on pytest's too.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dags"))
