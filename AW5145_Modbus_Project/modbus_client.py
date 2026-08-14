from pymodbus.client import ModbusTcpClient

class AW5145:
    def __init__(self, ip, port=9002, slave=1):
        self.ip = ip
        self.port = port
        self.slave = slave

    def connect(self):
        return True 

    def close(self):
        pass

    def read(self, address, count=1):
        client = ModbusTcpClient(self.ip, port=self.port)
        if not client.connect():
            client.close()
            return None
        try:
            r = client.read_holding_registers(address=address, count=count, device_id=self.slave)
            if r.isError():
                return None
            return r.registers
        finally:
            client.close()
