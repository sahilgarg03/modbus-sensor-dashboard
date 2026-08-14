import socket, time; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1); p="AOSONG_CONFIG,Airtel_9686683783,air42996"  
print("Broadcasting Wi-Fi configuration over the air..."); [s.sendto(("X" * (ord(c) + 40)).encode(), ("255.255.255.255", 18899)) for _ in range(40) for c in p]; s.close(); print("Complete!") 
