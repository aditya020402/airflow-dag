from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.providers.http.operators.http import HttpOperator
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator


with DAG(
    dag_id="resolution_25_ab18e2dd",
    description="Resolution plan to address high CPU usage in virtual machines on dev server farms caused by a background job.",
    start_date=datetime(2025, 1, 1),
    schedule=None,
    max_active_runs=1,
    catchup=False,
    tags=[],
    default_args={
        "retries": 1,
        "retry_delay": timedelta(seconds=60),
    },
) as dag:

    step_1 = BashOperator(
        task_id="step_1",
        bash_command="echo 'STUB op=SQLExecuteQueryOperator task=step_1 params=connection_id='dev_db_connection', sql='SELECT job_id, cpu_usage FROM job_logs WHERE cpu_usage > 80 ORDER BY cpu_usage DESC LIMIT 1''",
        execution_timeout=timedelta(seconds=300),
    )

    step_2 = BashOperator(
        task_id="step_2",
        bash_command="echo 'STUB op=HttpOperator task=step_2 params=url='http://internal-optimization-service/api/optimize-job', method='POST', headers={'Content-Type': 'application/json'}'",
        execution_timeout=timedelta(seconds=300),
    )

    step_3 = BashOperator(
        task_id="step_3",
        bash_command='echo \'STUB op=SQLExecuteQueryOperator task=step_3 params=connection_id=\'dev_db_connection\', sql="SELECT AVG(cpu_usage) as avg_cpu_usage FROM cpu_usage_logs WHERE timestamp > NOW() - INTERVAL \'1 HOUR\'"\'',
        execution_timeout=timedelta(seconds=300),
    )

    step_1 >> step_2
    step_2 >> step_3
