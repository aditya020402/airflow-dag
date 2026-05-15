#!/bin/bash
set -e

# Regenerate host keys if volume is fresh
ssh-keygen -A 2>/dev/null || true

# Allow SSH authorized_keys from env var for passwordless auth (optional)
if [ -n "$AIRFLOW_SSH_PUBKEY" ]; then
    mkdir -p /home/airflow/.ssh
    echo "$AIRFLOW_SSH_PUBKEY" > /home/airflow/.ssh/authorized_keys
    chmod 600 /home/airflow/.ssh/authorized_keys
    chown -R airflow:airflow /home/airflow/.ssh
fi

echo "[dummy-vm] Starting SSH server..."
exec /usr/sbin/sshd -D -e
