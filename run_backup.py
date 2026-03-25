#!/home/remis/Docker/sks-it-ansible/venv/bin/python3
import os
import sys
import subprocess
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from dotenv import load_dotenv
import re

# Pridedame esamą katalogą į paiešką, kad galėtume importuoti get_devices.py
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
try:
    from get_devices import fetch_devices
except ImportError:
    print("❌ Klaida: Nepavyko importuoti 'fetch_devices' iš 'get_devices.py'.")
    sys.exit(1)

load_dotenv()

def send_email_report(results):
    """Siunčia sukauptą ataskaitą per el. paštą naudojant Python smtplib."""
    mail_host = os.getenv("MAIL_HOST")
    mail_port = int(os.getenv("MAIL_PORT", 25))
    mail_user = os.getenv("MAIL_USER")
    mail_to = os.getenv("MAIL_TO")
    
    if not all([mail_host, mail_to]):
        print("⚠️ El. pašto siuntimas nebuvo sukonfigūruotas (trūksta MAIL_HOST arba MAIL_TO).")
        return

    msg = MIMEMultipart()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    msg['From'] = mail_user or "mtbckp@sks.lt"
    msg['To'] = mail_to
    msg['Subject'] = f"MikroTik Backup Ataskaita - {now}"

    # Sukonstruojame laišką (HTML formatas atrodo gražiau)
    body = f"""
    <html>
    <head>
        <style>
            table {{ border-collapse: collapse; width: 100%; }}
            th, td {{ padding: 8px; text-align: left; border-bottom: 1px solid #ddd; }}
            th {{ background-color: #f2f2f2; }}
            .success {{ color: green; font-weight: bold; }}
            .fail {{ color: red; font-weight: bold; }}
        </style>
    </head>
    <body>
        <h2>MikroTik Atsarginių Kopijų Ataskaita</h2>
        <p>Data: {now}</p>
        <table>
            <tr>
                <th>Objektas</th>
                <th>Įrenginys (IP)</th>
                <th>Identity</th>
                <th>Modelis</th>
                <th>Firmware</th>
                <th>Statusas</th>
                <th>Žinutė</th>
            </tr>
    """

    for res in results:
        status_class = "success" if res['status'] == "SĖKMINGA ✅" else "fail"
        body += f"""
            <tr>
                <td>{res['object']}</td>
                <td>{res['name']} ({res['ip']})</td>
                <td>{res.get('identity', '-')}</td>
                <td>{res.get('model', '-')}</td>
                <td>{res.get('firmware', '-')}</td>
                <td class="{status_class}">{res['status']}</td>
                <td>{res['message']}</td>
            </tr>
        """

    body += """
        </table>
        <br>
        <p><i>Tai yra automatinė žinutė iš SKS-IT Ansible sistemos.</i></p>
    </body>
    </html>
    """
    
    msg.attach(MIMEText(body, 'html'))

    try:
        with smtplib.SMTP(mail_host, mail_port) as server:
            # Jei yra slaptažodis, bandoma prisijungti
            mail_pass = os.getenv("MAIL_PASS")
            if mail_pass:
                server.login(mail_user, mail_pass)
            server.send_message(msg)
            print(f"✅ Ataskaita išsiųsta į {mail_to}")
    except Exception as e:
        print(f"❌ Klaida siunčiant el. paštą: {str(e)}")

def cleanup_old_backups(device_name, object_name, limit=10):
    """Pašalina seniausius atsarginių kopijų failus, palikdamas tik 'limit' kiekį."""
    # Nuvalome tarpus, nes Ansible dabar taip kuria katalogus ir failus
    clean_device = device_name.replace(' ', '_') if device_name else "unknown"
    clean_object = object_name.replace(' ', '_') if object_name else "unknown"
    
    backup_root = "./backups"
    folder = os.path.join(backup_root, clean_object, clean_device)
    
    if not os.path.exists(folder):
        return

    # Failai dabar yra savo pakatalogyje, todėl galime tiesiog imti visus .backup ir .rsc
    try:
        files = [f for f in os.listdir(folder) if (f.endswith(".backup") or f.endswith(".rsc"))]
        
        # Grupuojame failus pagal datą/laiką, kad išlaikytume poras (backup + config)
        backup_sets = {}
        for f in files:
            parts = f.split('_')
            if len(parts) >= 3:
                # Išgauname laiko dalį, pvz., 20260325_155656
                timestamp = "_".join(parts[-2:]).split('.')[0]
                if timestamp not in backup_sets:
                    backup_sets[timestamp] = []
                backup_sets[timestamp].append(f)
                
        # Rūšiuojame pagal laiko žymę (seniausi pirmiausia)
        sorted_timestamps = sorted(backup_sets.keys())
        
        if len(sorted_timestamps) > limit:
            to_delete_timestamps = sorted_timestamps[:-limit]
            print(f"  🧹 Valomi seni failai (paliekama {limit} naujausių)...")
            for ts in to_delete_timestamps:
                for f in backup_sets[ts]:
                    file_path = os.path.join(folder, f)
                    os.remove(file_path)
    except Exception as e:
        print(f"  ⚠️ Klaida valant senus failus: {str(e)}")

def update_mt_bckp_table(device_id, identity, model, firmware, status, message):
    """Įrašo atsarginės kopijos informaciją į mt_bckp lentelę."""
    import mysql.connector
    from get_devices import get_db_connection
    
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        query = """
            INSERT INTO mt_bckp (device_id, identity, model, firmware, last_backup, status, message)
            VALUES (%s, %s, %s, %s, NOW(), %s, %s)
            ON DUPLICATE KEY UPDATE
                identity = VALUES(identity),
                model = VALUES(model),
                firmware = VALUES(firmware),
                last_backup = VALUES(last_backup),
                status = VALUES(status),
                message = VALUES(message)
        """
        cursor.execute(query, (device_id, identity, model, firmware, status, message))
        
        conn.commit()
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"  ⚠️ Klaida įrašant į DB (mt_bckp): {str(e)}")

def run_backup_for_device(device):
    """Paleidžia Ansible playbook vienam konkrečiam įrenginiui."""
    ip = device.get('ip')
    name = device.get('name', 'Nenurodyta')
    obj = device.get('object_name', 'Default')
    device_id = device.get('id')
    
    ansible_playbook_path = "/home/remis/Docker/sks-it-ansible/venv/bin/ansible-playbook"
    playbook_file = "/home/remis/Docker/sks-it-ansible/backup_mikrotik.yml"
    
    print(f"--- [ {name} ({ip}) ] ---")
    
    command = [ansible_playbook_path, playbook_file, "--limit", ip]
    
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            universal_newlines=True
        )

        full_output = ""
        for line in process.stdout:
            print(f"  {line}", end="")
            full_output += line
        
        process.wait()
        
        # Tikriname 'PLAY RECAP' dalį, kad sužinotume tikrą statusą
        # Net jei exit code yra 0, Ansible gali būti 'rescued=1', kas reiškia klaidą
        recap_match = re.search(rf'{ip}\s*:\s*(.*)', full_output)
        is_success = process.returncode == 0
        if recap_match:
            recap_stats = recap_match.group(1)
            if "failed=0" not in recap_stats or "unreachable=0" not in recap_stats or "rescued=0" not in recap_stats:
                if "failed=0" not in recap_stats or "unreachable=0" not in recap_stats or ("rescued=" in recap_stats and "rescued=0" not in recap_stats):
                    is_success = False

        # Ištraukiame tapatybę ir resursus iš Ansible debug išvesties
        identity = "unknown"
        model = "unknown"
        firmware = "unknown"
        
        # Ieškome tapatybės (identity)
        id_match = re.search(r'"identity":\s*"(.*?)"', full_output)
        if id_match:
            identity = id_match.group(1).replace('name: ', '').strip()
            
        # Ieškome modelio (board-name)
        # Bandoma rasti board-name iš JSON išvesties
        model_match = re.search(r'board-name":\s*"(.*?)"', full_output)
        if not model_match:
            # Jei nepavyko, ieškoma tiesiogiai tekste
            model_match = re.search(r'board-name:\s*(.*?)(?=\\n|",|$)', full_output)
        
        if model_match:
            model = model_match.group(1).replace('\\"', '').replace('"', '').strip()
            
        # Ieškome versijos (version)
        ver_match = re.search(r'version":\s*"(.*?)"', full_output)
        if not ver_match:
            ver_match = re.search(r'version:\s*(.*?)(?=\\n|",|$)', full_output)
            
        if ver_match:
            firmware = ver_match.group(1).replace('\\"', '').replace('"', '').strip()

        if is_success:
            update_mt_bckp_table(device_id, identity, model, firmware, "SĖKMINGA", "Kopija sėkmingai sukurta.")
            return {
                'ip': ip, 'name': name, 'object': obj,
                'identity': identity, 'model': model, 'firmware': firmware,
                'status': "SĖKMINGA ✅", 
                'message': "Kopija sėkmingai sukurta ir parsiųsta."
            }
        else:
            # Ieškome klaidos pranešimo išvestyje
            error_match = re.search(r'fatal:.*?=>\s*(.*)', full_output, re.DOTALL)
            error_msg = error_match.group(1).strip() if error_match else "Nenustatyta vykdymo klaida"
            
            # Išvalome JSON pranešimą
            if 'msg": "' in error_msg:
                error_msg = error_msg.split('msg": "')[-1].split('"}')[0]
                
            update_mt_bckp_table(device_id, identity, model, firmware, "NEPAVYKO", error_msg[:200])
            return {
                'ip': ip, 'name': name, 'object': obj,
                'identity': identity, 'model': model, 'firmware': firmware,
                'status': "NEPAVYKO ❌", 
                'message': f"Klaida: {error_msg[:150]}..."
            }
            
    except Exception as e:
        return {
            'ip': ip, 'name': name, 'object': obj,
            'status': "KRITINĖ KLAIDA ❌", 
            'message': str(e)
        }

def main():
    target_ip = sys.argv[1] if len(sys.argv) > 1 else None
    
    # Gaudome įrenginių sąrašą iš duomenų bazės
    print("Gaunamas įrenginių sąrašas iš DB...")
    all_devices = fetch_devices(target_ip)
    
    if not all_devices:
        print("❌ Nerasta jokių įrenginių.")
        return

    print(f"Iš viso apdorojama įrenginių: {len(all_devices)}")
    results = []
    
    for device in all_devices:
        res = run_backup_for_device(device)
        results.append(res)
        
        # Jei sėkminga, atliekame valymą
        if res['status'] == "SĖKMINGA ✅":
            cleanup_old_backups(res['name'], res['object'])
            
        print("\n")

    # Siunčiame el. pašto ataskaitą tik jei apdorojome visą grupę (nebūtinai)
    # Galite pasirinkti siųsti visada arba tik tada, kai paleidžiama be argumentų
    send_email_report(results)
    
    print("--- Visas procesas baigtas ---")
    for res in results:
        print(f"{res['ip']}: {res['status']}")

if __name__ == "__main__":
    main()
