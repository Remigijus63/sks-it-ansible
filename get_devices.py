#!/home/remis/Docker/sks-it-ansible/venv/bin/python3
import os
import mysql.connector
from dotenv import load_dotenv
import argparse
import json
from cryptography.fernet import Fernet

# Load environment variables from .env file
load_dotenv()

def decrypt_password(encrypted_password):
    if not encrypted_password:
        return None
    try:
        key = os.getenv("ENCRYPTION_KEY")
        if not key:
            return encrypted_password
        f = Fernet(key.encode())
        return f.decrypt(encrypted_password.encode()).decode()
    except Exception:
        # If decryption fails, maybe it's not encrypted
        return encrypted_password

def get_db_connection():
    required_vars = ["DB_HOST", "DB_USER", "DB_PASSWORDD", "DB_DB"]
    for var in required_vars:
        if not os.getenv(var):
            raise EnvironmentError(f"Missing required environment variable: {var}")
            
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORDD"),
        database=os.getenv("DB_DB")
    )

def fetch_devices(target_ip=None):
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        
        # Join devices with objects_groups to get group/object name
        base_query = """
            SELECT d.*, o.object_name 
            FROM devices d 
            LEFT JOIN objects_groups o ON d.objects_groups_id = o.id 
            WHERE d.hosts_groups_id =1
        """
        
        if target_ip:
            query = base_query + " AND d.ip = %s"
            cursor.execute(query, (target_ip,))
        else:
            cursor.execute(base_query)
            
        rows = cursor.fetchall()
        
        cursor.close()
        conn.close()
        #print(rows)
        return rows
    except mysql.connector.Error as err:
        print(f"Error connecting to database: {err}")
        return []



def main():
    parser = argparse.ArgumentParser(description="Fetch MikroTik devices from DB for Ansible.")
    parser.add_argument("--ip", help="Filter for a specific device IP.")
    parser.add_argument("--list", action="store_true", help="Ansible dynamic inventory list format.")
    parser.add_argument("--host", help="Ansible dynamic inventory host format.")
    args = parser.parse_args()

    if args.list:
        devices = fetch_devices()
        inventory = {
            'mikrotik_group': {
                'hosts': [],
                'vars': {
                    'ansible_network_os': 'community.routeros.routeros',
                    'ansible_connection': 'ansible.netcommon.network_cli'
                }
            },
            '_meta': {
                'hostvars': {}
            }
        }
        for device in devices:
            ip = device.get('ip')
            if ip:
                # Decrypting password
                raw_password = device.get('password')
                decrypted_password = decrypt_password(raw_password) if raw_password else os.getenv("MT_BCKP")
                
                # Selecting user
                user = device.get('user') or os.getenv("MT_USER", "admin")
                
                inventory['mikrotik_group']['hosts'].append(ip)
                inventory['_meta']['hostvars'][ip] = {
                    'ansible_host': ip,
                    'ansible_user': user,
                    'ansible_ssh_pass': decrypted_password,
                    'ansible_password': decrypted_password,
                    'ansible_ssh_common_args': '-o PreferredAuthentications=password,publickey -o IdentitiesOnly=yes',
                    'device_name': device.get('name'),
                    'object_name': device.get('object_name') or "default",
                    'ansible_port': device.get('port') or 22,
                }
        print(json.dumps(inventory, indent=2))
        return

    if args.host:
        # Simple host vars for Ansible if requested specifically
        print(json.dumps({}))
        return

    # Original functionality for manual check
    devices = fetch_devices(args.ip)
    
    if not devices:
        if args.ip:
            print(f"Device with IP {args.ip} not found in hosts group ID 1.")
        else:
            print("No devices found in hosts group ID 1.")
        return

    print(f"Found {len(devices)} device(s):")
    for device in devices:
        device_ip = device.get('ip')
        device_name = device.get('name') or "Unnamed"
        object_name = device.get('object_name') or "default"
        print(f" - IP: {device_ip:<15} | Name: {device_name:<15} | Object: {object_name}")

if __name__ == "__main__":
    main()
