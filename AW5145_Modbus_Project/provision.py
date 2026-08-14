import socket
import time

# Final locked credentials targeting your Airtel router
SSID = "Airtel_9686683783"
PASSWORD = "air42996"

def broadcast_smartconfig(ssid, password):
    # Establish a raw UDP socket configured for network-wide broadcasting
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    
    # Format string payload matching the factory ESP-Touch decoder frame matrix
    payload = f"AOSONG_CONFIG,{ssid},{password}"
    print(f"Sending SmartConfig frames from Desktop for Wi-Fi: {ssid}...")
    
    # Broadcast the data matrix rhythmically across standard port 18899
    for loop in range(40):
        # We encode data directly using individual string array sequence slices
        for char in payload:
            # We alter the length padding dynamically to map ASCII integer profiles
            pad_length = ord(char) + 40  
            dummy_buffer = b"X" * pad_length
            
            # Blast the structural frame size into the air for the sensor antenna to catch
            sock.sendto(dummy_buffer, ("255.255.255.255", 18899))
        time.sleep(0.3)
        
    sock.close()
    print("Desktop broadcast sequence completed successfully!")

if __name__ == "__main__":
    broadcast_smartconfig(SSID, PASSWORD)
