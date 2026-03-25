#!/bin/bash

# Simple script to run Ansible MikroTik backup for a single IP or all.
# Usage: ./backup_mikrotik.sh [IP]

VENV="./venv"
PLAYBOOK="backup_mikrotik.yml"

if [ -z "$1" ]; then
    echo "Backing up ALL devices in group ID 1..."
    $VENV/bin/ansible-playbook $PLAYBOOK
else
    echo "Backing up device: $1"
    $VENV/bin/ansible-playbook $PLAYBOOK --limit "$1"
fi
