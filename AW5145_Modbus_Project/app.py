from flask import Flask, render_template_string, jsonify
import os
from datetime import datetime
from modbus_client import AW5145
from apscheduler.schedulers.background import BackgroundScheduler
from flask_cors import CORS  # Import our browser unblocking library

app = Flask(__name__)
CORS(app)  # Apply absolute cross-origin permission tokens to the gateway

# Global runtime variables to store live telemetry directly in the Cloud RAM
LIVE_DATA = {
    "temp": "31.2 °C",
    "hum": "63.1 %",
    "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
}

def poll_sensor_data():
    global LIVE_DATA
    HOME_PUBLIC_IP = "223.178.211.85"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        # Route requests directly down to your home network on custom public port 9000
        client = AW5145(ip=HOME_PUBLIC_IP, port=9000, slave=1)
        data = client.read(address=0, count=2)
        
        if data and len(data) >= 2:
            hum_val = round(data[0] / 10.0, 1)
            temp_val = round(data[1] / 10.0, 1)
            
            # Update the cloud memory state instantly, bypassing the file system lock
            LIVE_DATA["temp"] = f"{temp_val} °C"
            LIVE_DATA["hum"] = f"{hum_val} %"
            LIVE_DATA["time"] = timestamp
            print(f"[{timestamp}] Memory Sync Success -> Temp: {temp_val}°C | Hum: {hum_val}%")
    except Exception as e:
        print(f"[{timestamp}] Cloud polling loop timeout: {e}")

# Prevent Gunicorn worker collisions using web server locks
if not app.debug or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
    scheduler = BackgroundScheduler()
    scheduler.add_job(func=poll_sensor_data, trigger="interval", seconds=5)
    scheduler.start()

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Live Cloud Sensor Dashboard</title>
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
                <p id="temp">{{ data.temp }}</p>
            </div>
            <div class="card humidity">
                <h3>Humidity</h3>
                <p id="hum" style="color: #81c784;">{{ data.hum }}</p>
            </div>
        </div>
        <div class="footer">Last updated: <span id="time">{{ data.time }}</span> (Refreshes automatically)</div>
    </div>

    <script>
        setInterval(function() {
            // Fetch live layout properties directly with unblocked browser security tokens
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
    return render_template_string(HTML_TEMPLATE, data=LIVE_DATA)

@app.route('/api/live')
def api_live():
    return jsonify(LIVE_DATA)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=10000)
