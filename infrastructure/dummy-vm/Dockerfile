FROM alpine:3.19

RUN apk add --no-cache openssh bash curl python3

# Create the airflow SSH user
RUN adduser -D -s /bin/bash airflow && \
    echo "airflow:airflow" | chpasswd && \
    mkdir -p /home/airflow/.ssh && \
    chown airflow:airflow /home/airflow/.ssh && \
    chmod 700 /home/airflow/.ssh

# SSH server config — allow password auth, permit airflow user
RUN ssh-keygen -A && \
    sed -i 's/#PasswordAuthentication yes/PasswordAuthentication yes/' /etc/ssh/sshd_config && \
    sed -i 's/#PermitRootLogin prohibit-password/PermitRootLogin no/' /etc/ssh/sshd_config && \
    echo "AllowUsers airflow" >> /etc/ssh/sshd_config && \
    echo "PubkeyAuthentication yes" >> /etc/ssh/sshd_config

# Install fake system tools that Airflow operators will call
COPY fake-tools/ /usr/local/bin/
RUN chmod +x /usr/local/bin/systemctl \
              /usr/local/bin/docker \
              /usr/local/bin/kubectl \
              /usr/local/bin/iptables \
              /usr/local/bin/ufw \
              /usr/local/bin/service \
              /usr/local/bin/pg_dump \
              /usr/local/bin/vacuumdb \
              /usr/local/bin/rabbitmqctl

# Runtime scripts dir visible to the airflow user
RUN mkdir -p /opt/scripts && chown airflow:airflow /opt/scripts

EXPOSE 22

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

CMD ["/entrypoint.sh"]
