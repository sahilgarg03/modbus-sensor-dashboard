from flask import Flask, render_template_string, jsonify, request
from datetime import datetime
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

# Global variables initialized to store telemetry live in the cloud RAM state
LIVE_DATA = {
    "temp": "Waiting...",
    "hum": "Waiting...",
    "time": "Never"
}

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
        <div class="device-badge">PROXIED VIA LOCAL BRIDGE (ID: 1)</div>
        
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

# Secure Inbound API Endpoint for your local laptop to push fresh values up to the cloud
@app.route('/api/update', methods=['POST'])
def api_update():
    global LIVE_DATA
    incoming_payload = request.get_json()
    
    if incoming_payload and "temp" in incoming_payload and "hum" in incoming_payload:
        LIVE_DATA["temp"] = incoming_payload["temp"]
        LIVE_DATA["hum"] = incoming_payload["hum"]
        LIVE_DATA["time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return jsonify({"status": "Cloud RAM Synchronization Complete"}), 200
        
    return jsonify({"error": "Malformed Data Payload"}), 400

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=10000)
