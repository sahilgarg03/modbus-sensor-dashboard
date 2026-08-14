import os
import csv
from datetime import datetime
from modbus_client import AW5145

# Find your current public home internet address to hit your router ports
HOME_PUBLIC_IP = "223.178.211.85"
CSV_PATH = os.path.join("logs", "data.csv")
os.makedirs("logs", exist_ok=True)

def run_poll():
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        # Establish a secure connection to your hardware node over Port 502
        client = AW5145(ip=HOME_PUBLIC_IP, port=502, slave=1)
        data = client.read(address=0, count=2)
        
        if data and len(data) >= 2:
            hum = round(data[0] / 10.0, 1)
            temp = round(data[1] / 10.0, 1)
            
            # Write the single data frame out to our centralized CSV file database
            with open(CSV_PATH, "a", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([timestamp, temp, hum])
            print(f"[{timestamp}] Cron Poll Success -> Temp: {temp}°C | Hum: {hum}%")
    except Exception as e:
        print(f"[{timestamp}] Cron network connection drop: {e}")

if __name__ == "__main__":
    run_poll()
