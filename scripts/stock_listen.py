"""Read-only UART listener: capture what the device prints for N seconds."""
import serial, time, sys

PORT = "/dev/cu.usbserial-1130"
secs = int(sys.argv[1]) if len(sys.argv) > 1 else 90
s = serial.Serial(PORT, 115200, timeout=0.5, exclusive=True)
s.setDTR(False)
s.setRTS(False)
t0 = time.time()
out = open("/tmp/stock_listen.log", "wb")
while time.time() - t0 < secs:
    d = s.read(8192)
    if d:
        out.write(d)
        out.flush()
out.close()
print(f"captured {secs}s -> /tmp/stock_listen.log")
