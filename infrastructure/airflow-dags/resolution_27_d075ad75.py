from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.providers.http.operators.http import HttpOperator
from airflow.providers.ssh.operators.ssh import SSHOperator


with DAG(
    dag_id="resolution_27_d075ad75",
    description="Resolution plan for high CPU usage in production servers due to a background task.",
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
        bash_command="echo 'STUB op=HttpOperator task=step_1 params=url='http://internal-monitoring-service/api/v1/tasks/high-cpu', method='GET''",
        execution_timeout=timedelta(seconds=60),
    )

    step_2 = BashOperator(
        task_id="step_2",
        bash_command="echo 'STUB op=SSHOperator task=step_2 params=host='production-server-01', service_name='background-task-service', ssh_key_secret='prod_ssh_key''",
        execution_timeout=timedelta(seconds=120),
    )

    step_3 = BashOperator(
        task_id="step_3",
        bash_command="echo 'STUB op=SSHOperator task=step_3 params=host='production-server-01', log_path='/var/log/background-task', older_than_days=30'",
        execution_timeout=timedelta(seconds=180),
    )

    step_4 = BashOperator(
        task_id="step_4",
        bash_command="echo 'STUB op=HttpOperator task=step_4 params=url='http://internal-monitoring-service/api/v1/alerts/setup', method='POST', body={'alert_type': 'cpu_usage', 'threshold': 80, 'action': 'notify'}'",
        execution_timeout=timedelta(seconds=60),
    )

    step_1 >> step_2
    step_2 >> step_3
    step_3 >> step_4
