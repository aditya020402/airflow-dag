from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.providers.ssh.operators.ssh import SSHOperator


with DAG(
    dag_id="resolution_24_1604cdd0",
    description="Resolution plan for SSH access issue on a virtual machine in the development environment.",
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

    step_1 = SSHOperator(
        task_id="step_1",
        execution_timeout=timedelta(seconds=60),
        ssh_conn_id="dev_vm_ssh_key",
        remote_host="dev-vm.example.com",
        command="sudo systemctl restart ssh"
    )


