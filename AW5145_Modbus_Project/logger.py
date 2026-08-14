import time
import os
import json
import config
from modbus_client import AW5145

# Load register map
with open("register_map.json", "r") as f:
    m = json.load(f)

dev = AW5145(config.DEVICE_IP, config.PORT, config.SLAVE_ID)

print(f"Starting logger for sensor at {config.DEVICE_IP}:{config.PORT}...")
os.makedirs("logs", exist_ok=True)

while True:
    try:
        temp_raw = dev.read(m["temperature"])
        hum_raw = dev.read(m["humidity"])
        
        if temp_raw is not None and hum_raw is not None:
            t = temp_raw[0] / 10.0
            h = hum_raw[0] / 10.0
            print(f"Temperature: {t}°C | Humidity: {h}%")
            
            # Log to CSV
            with open(os.path.join("logs", "data.csv"), "a") as log_file:
                log_file.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')},{t},{h}\n")
        else:
            print("Sensor is online but busy/refusing the request. Retrying...")
            
    except Exception as e:
        print(f"Error reading data: {e}")
        
    time.sleep(config.LOG_INTERVAL)
