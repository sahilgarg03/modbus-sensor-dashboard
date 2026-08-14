from flask import Flask, render_template_string, jsonify
import pandas as pd
import os
import csv
from datetime import datetime
from modbus_client import AW5145
from apscheduler.schedulers.background import BackgroundScheduler

app = Flask(__name__)
CSV_PATH = os.path.join("logs", "data.csv")
os.makedirs("logs", exist_ok=True)

def poll_sensor_data():
    HOME_PUBLIC_IP = "223.178.211.85"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        # Initialize a single, isolated network probe over Port 502
        client = AW5145(ip=HOME_PUBLIC_IP, port=502, slave=1)
        data = client.read(address=0, count=2)
        
        if data and len(data) >= 2:
            hum = round(data / 10.0, 1)
            temp = round(data / 10.0, 1)
            
            with open(CSV_PATH, "a", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([timestamp, temp, hum])
            print(f"[{timestamp}] Free Poll Success -> Temp: {temp}°C | Hum: {hum}%")
    except Exception as e:
        print(f"[{timestamp}] Free Poll Tracking Dropout: {e}")

# Process verification engine to prevent worker collisions
if not app.debug or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
    scheduler = BackgroundScheduler()
    scheduler.add_job(func=poll_sensor_data, trigger="interval", seconds=10)
    scheduler.start()

def get_latest_data():
    if not os.path.exists(CSV_PATH) or os.stat(CSV_PATH).st_size == 0:
        return "No Data", "No Data", "N/A"
    try:
        df = pd.read_csv(CSV_PATH, names=["Timestamp", "Temperature", "Humidity"])
        latest_temp = f"{df['Temperature'].iloc[-1]} °C"
        latest_hum = f"{df['Humidity'].iloc[-1]} %"
        latest_time = df['Timestamp'].iloc[-1]
        return latest_temp, latest_hum, latest_time
    except:
        return "Loading...", "Loading...", "N/A"

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Free Cloud Sensor Dashboard</title>
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; margin: 0; padding: 40px; background-color: #1e1e24; color: #fff; text-align: center; }
        .container { max-width: 600px; margin: auto; background: #2a2a35; padding: 30px; border-radius: 15px; box-shadow: 0 8px 16px rgba(0,0,0,0.3); }
        h1 { margin-bottom: 5px; color: #4fc3f7; }
        .device-badge { display: inline-block; background: #ffb74d; color: #1e1e24; font-weight: bold; padding: 5px 15px; border-radius: 20px; font-size: 14px; margin-bottom: 25px; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-bottom: 20px; }
        .card { background: #333344; padding: 20px; border-radius: 10px; border-left: 5px solid #4fc3f7; }
        .card.humidity { border-left-color: #81c784; }
        h3 { margin: 0; font-size: 16px; color: #aaa; text-transform: uppercase; }
        p { margin: 10px 0 0; font-size: 32px; font-weight: bold; }
        .footer { font-size: 12px; color: #777; margin-top: 15px; }
    </style>
</head>
<body>
    <div class="container">
        <h1>AW5145W Live Telemetry</h1>
        <div class="device-badge">DEVICE ID (SLAVE ID): 1</div>
        
        <div class="grid">
            <div class="card">
                <h3>Temperature</h3>
                <p id="temp">{{ temp }}</p>
            </div>
            <div class="card humidity">
                <h3>Humidity</h3>
                <p id="hum" style="color: #81c784;">{{ hum }}</p>
            </div>
        </div>
        <div class="footer">Last updated: <span id="time">{{ time }}</span> (Refreshes automatically)</div>
    </div>

    <script>
        setInterval(function() {
            fetch('/api/live')
                .then(res => res.json())
                .then(data => {
                    document.getElementById('temp').innerText = data.temp;
                    document.getElementById('hum').innerText = data.hum;
                    document.getElementById('time').innerText = data.time;
                });
        }, 2000);
    </script>
</body>
</html>
"""

@app.route('/')
def home():
    t, h, tm = get_latest_data()
    return render_template_string(HTML_TEMPLATE, temp=t, hum=h, time=tm)

@app.route('/api/live')
def api_live():
    t, h, tm = get_latest_data()
    return jsonify({"temp": t, "hum": h, "time": tm})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=10000)
