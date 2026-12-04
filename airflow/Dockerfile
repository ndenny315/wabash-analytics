# Airflow image for wabash-analytics: the official image plus pymssql, the
# SQL Server driver used by the extract. Built by docker compose.
FROM apache/airflow:3.4.0-python3.12

# Airflow's constraints file pins every package to versions tested with this release.
ARG CONSTRAINTS=https://raw.githubusercontent.com/apache/airflow/constraints-3.4.0/constraints-3.12.txt
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/requirements.txt --constraint "${CONSTRAINTS}"
