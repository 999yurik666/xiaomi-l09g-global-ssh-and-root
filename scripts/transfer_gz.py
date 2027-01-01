"""Stream a binary file into U-Boot RAM over UART via pipelined mw.l/mw.q
commands, with per-chunk device-side crc32 verification and chunk retry.

No loadb/loads/kermit in this U-Boot build — mw.* at ~4-8 B/command is the
only writer. Window pipelining keeps 2 commands in flight (echo-matched, in
order); each 64 KiB chunk is verified with the device `crc32` command.

Usage:
  python3 transfer_gz.py <file> <ram_addr_hex> [--word l|q] [--chunk 65536]
                          [--window 2] [--dry]
  python3 transfer_gz.py smoke            # 240 B test cpio gz -> 0x3000000
"""
import serial, time, re, sys, argparse, zlib

PORT = "/dev/cu.usbserial-1130"
PROMPT = b"axg_s420_v1_gva#"


def open_port():
    s = serial.Serial(PORT, 115200, timeout=0.05, exclusive=True)
    s.setDTR(False)
    s.setRTS(False)
    return s


def sync(s, wait_s=6):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < wait_s:
        s.write(b"\r")
        d = s.read(512)
        if d:
            buf = buf[-4096:] + d
            if PROMPT in buf:
                time.sleep(0.5)
                s.reset_input_buffer()
                return True
        time.sleep(0.1)
    return False


def send_windowed(s, cmds, window):
    """Send commands keeping `window` in flight; match echoes in order."""
    rxbuf = b""
    pending = []

    def wait_oldest():
        nonlocal rxbuf
        deadline = time.time() + 15
        while pending[0].encode() not in rxbuf:
            # read only what's available: Serial.read(n) blocks for ALL n
            # bytes (up to timeout) — that latency dominates the transfer
            d = s.read(max(s.in_waiting, 1))
            if d:
                rxbuf += d
            if time.time() > deadline:
                raise RuntimeError(f"echo timeout for {pending[0]!r}")

    for cmd in cmds:
        s.write((cmd + "\r").encode())
        pending.append(cmd)
        if len(pending) >= window:
            wait_oldest()
            idx = rxbuf.index(pending[0].encode())
            rxbuf = rxbuf[idx + len(pending[0]):]
            pending.pop(0)
    while pending:
        wait_oldest()
        idx = rxbuf.index(pending[0].encode())
        rxbuf = rxbuf[idx + len(pending[0]):]
        pending.pop(0)


def device_crc32(s, addr, ln):
    """Run `crc32 addr len` on device; return the printed checksum or None."""
    s.reset_input_buffer()
    s.write(f"crc32 {addr:x} {ln:x}\r".encode())
    rx = b""
    deadline = time.time() + 30
    while time.time() < deadline:
        d = s.read(max(s.in_waiting, 1))
        if d:
            rx += d
        m = re.search(rb"==>\s*([0-9A-Fa-f]{8})", rx)
        if m and rx.rstrip().endswith(PROMPT):
            return int(m.group(1), 16)
    return None


def chunk_cmds(data_off, blob, addr, word):
    ws = 4 if word == "l" else 8
    out = []
    for i in range(0, len(blob), ws):
        w = blob[i:i + ws]
        v = int.from_bytes(w, "little")
        out.append(f"mw.{word} {addr + data_off + i:x} {v:x}")
    return out


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "smoke":
        file, addr = "/tmp/smoke.cpio.gz", "3000000"
        rest = sys.argv[2:]
    else:
        file, addr, rest = sys.argv[1], sys.argv[2], sys.argv[3:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--word", default="l", choices=["l", "q"])
    ap.add_argument("--chunk", type=lambda x: int(x, 0), default=65536)
    ap.add_argument("--window", type=int, default=2)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(rest)

    data = open(file, "rb").read()
    ws = 4 if a.word == "l" else 8
    data = data + b"\0" * ((-len(data)) % ws)
    total = len(data)
    nch = (total + a.chunk - 1) // a.chunk
    addr = int(addr, 16)
    print(f"{file}: {total} B ({total / 1024:.0f} KiB) -> 0x{addr:x}, "
          f"mw.{a.word}, {nch} chunks")

    if a.dry:
        cc = chunk_cmds(0, data, addr, a.word)
        print(f"{len(cc)} commands, first 3: {cc[:3]}")
        return

    s = open_port()
    if not sync(s):
        print("NO PROMPT — abort")
        return 1
    t0 = time.time()
    for ci in range(nch):
        off = ci * a.chunk
        blob = data[off:off + a.chunk]
        ok = False
        for attempt in range(1, 4):
            try:
                send_windowed(s, chunk_cmds(off, blob, addr, a.word), a.window)
                hc = zlib.crc32(blob) & 0xFFFFFFFF
                dc = device_crc32(s, addr + off, len(blob))
                if dc == hc:
                    ok = True
                    break
                print(f"[chunk {ci + 1}] CRC mismatch: host {hc:08X} dev {dc} "
                      f"(attempt {attempt})", flush=True)
            except (RuntimeError, OSError) as e:
                print(f"[chunk {ci + 1}] error: {e} (attempt {attempt})",
                      flush=True)
            if not sync(s, 10):
                print("lost prompt — abort")
                return 1
        if not ok:
            print(f"chunk {ci + 1} FAILED after 3 attempts")
            return 1
        done = off + len(blob)
        rate = done / max(time.time() - t0, 0.001)
        eta = (total - done) / max(rate, 1)
        print(f"[{ci + 1}/{nch}] {done / 1024:.0f}/{total / 1024:.0f} KiB ok "
              f"({rate / 1024:.2f} KiB/s, ETA {eta / 60:.1f} min)", flush=True)

    hc = zlib.crc32(data) & 0xFFFFFFFF
    dc = device_crc32(s, addr, total)
    print(f"FULL verify: host {hc:08X} dev {dc} -> "
          f"{'OK' if dc == hc else 'MISMATCH'}")
    print("next: unzip <staging> <dest>  (or md.l spot check)")


if __name__ == "__main__":
    sys.exit(main() or 0)
