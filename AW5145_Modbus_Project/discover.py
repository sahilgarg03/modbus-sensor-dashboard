import time
import config
from modbus_client import AW5145

dev=AW5145(config.DEVICE_IP,config.PORT,config.SLAVE_ID)
dev.connect()
last={}
while True:
    for reg in range(config.SCAN_START,config.SCAN_END):
        v=dev.read(reg)
        if not v:
            continue
        v=v[0]
        if reg not in last:
            last[reg]=v
        elif last[reg]!=v:
            print(f"Register {reg}: {last[reg]} -> {v}")
            last[reg]=v
    time.sleep(1)
