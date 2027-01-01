"""Stage 3: full-partition flash of the flag-fixed gzip image via U-Boot.

Why: a partial `store write` damaged the block's OOB/ECC consistency (the
kernel now I/O-errors on mtdblock4 sector 0). The factory-equivalent path =
erase the WHOLE partition + write the WHOLE image through the same U-Boot
store layer, so every page has consistent OOB. Then the kernel reads it
like a factory flash.

Steps (assumes the recovery shell is alive -> self-reboot into U-Boot):
  1. reboot the shell, catch the U-Boot prompt
  2. transfer /tmp/syswork/new-system-v5.squashfs -> RAM 0x3000000
     (transfer_gz.py, mw.q, 64K chunks, crc32-verified per chunk)
  3. store erase partition system
  4. store write system 3000000 0 <size>
  5. store read system 2000000 0 <size>; crc32 verify vs the local image
  6. boot the recovery shell; mkdir+devtmpfs; mount mtdblock4 -> MNT-OK?
  7. kernel-side full readback md5 vs the patched gzip md5
  8. reboot to stock
"""
import serial, time, sys, re, zlib, subprocess

PORT = "/dev/cu.usbserial-1130"
PROMPT = b"axg_s420_v1_gva#"
IMG = "/tmp/syswork/new-system-v5.squashfs"
IMG_MD5 = "3629c7b79aea43a4c65d6eaf697fcb47"
STAGE_ADDR = 0x3000000
VERIFY_ADDR = 0x2000000

RECOVERY_BOOTARGS = ("root=/dev/mtdblock4 rootfstype=squashfs rootwait "
                     "rdinit=/bin/sh console=ttyS0,115200 "
                     "no_console_suspend earlycon=aml_uart,0xff803000 loglevel=7")


def hardened_prompt(tail):
    return tail.rstrip().endswith(PROMPT) and tail.count(PROMPT) >= 1


COUNTDOWN = b"stop autoboot"


def open_port():
    s = serial.Serial(PORT, 115200, timeout=0.2, exclusive=True)
    s.setDTR(False)
    s.setRTS(False)
    return s


def cmd(s, c, wait=40):
    s.reset_input_buffer()
    s.write((c + "\r").encode())
    raw = b""
    end = time.time() + wait
    while time.time() < end:
        d = s.read(4096)
        if d:
            raw += d
        if c.encode() in raw and raw.rstrip().endswith(PROMPT):
            break
    print(f"$ {c}", flush=True)
    out = raw.decode("utf-8", "replace")
    print(out[-1200:], flush=True)
    print("---", flush=True)
    return out


def catch(s, timeout, tag):
    # Two ways to win: see the autoboot countdown text -> \r aborts it and
    # the prompt prints; or see the prompt itself. Polling starts instantly
    # (the countdown is only 1 s long), and \r is also sent on every tick so
    # a countdown we only notice late is still aborted.
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        s.write(b"\r")
        d = s.read(1024)
        if d:
            buf = buf[-8192:] + d
            if COUNTDOWN in buf[-1200:]:
                s.write(b"\r")  # abort autoboot now
            elif hardened_prompt(buf[-600:]):
                print(f"[{tag}] prompt caught after {time.time()-t0:.0f}s", flush=True)
                return True
        time.sleep(0.05)
    print(f"[{tag}] NOT caught", flush=True)
    return False


def boot_recovery_and_probe(s):
    cmd(s, "setenv bootargs " + RECOVERY_BOOTARGS)
    cmd(s, "imgread kernel recovery 0x1080000")
    s.reset_input_buffer()
    s.write(b"bootm 0x1080000\r")
    raw = b""
    end = time.time() + 50
    while time.time() < end:
        d = s.read(4096)
        if d:
            raw += d
    time.sleep(6)
    raw += s.read(65536)
    tail = raw[-1500:].decode("utf-8", "replace")
    if "panic" in tail.lower():
        print("bootm panic:", tail[-500:], flush=True)
        return False
    s.reset_input_buffer()
    s.write(b"\recho TAKT-ALIVE\r")
    time.sleep(1.5)
    resp = b""
    end = time.time() + 8
    while time.time() < end:
        d = s.read(4096)
        if d:
            resp += d
        if b"TAKT-ALIVE" in resp:
            break
    return b"TAKT-ALIVE" in resp


def main():
    img = open(IMG, "rb").read()
    size = len(img)
    img_crc = f"{zlib.crc32(img) & 0xFFFFFFFF:08x}"
    print(f"image: {size} B, md5 {IMG_MD5}, crc32 {img_crc}", flush=True)

    s = open_port()
    time.sleep(0.8)
    s.reset_input_buffer()
    # If the recovery shell is alive: these two lines reboot it into U-Boot.
    # If not (silent stock boot): harmless no-ops, and the catch below waits
    # for a manual power-cycle. No cmd() waits here — the countdown is 1 s
    # and starts the moment the kernel dies, so the catch loop must be
    # running before `reboot` is even written.
    s.write(b"echo ALIVE\r")
    time.sleep(1.0)
    print("=== rebooting / waiting for U-Boot (power-cycle if no shell) ===", flush=True)
    s.reset_input_buffer()
    s.write(b"reboot\r")
    if not catch(s, 3600, "warm"):
        return 1
    time.sleep(1.0)

    # 2. transfer (transfer_gz opens its own port; run as a subprocess).
    # window MUST be small: U-Boot has no software RX buffering, and the
    # prompt print between commands is the window where RX overflows —
    # window=24 killed the first attempt (lost echo at chunk 1). Echo-paced
    # window=2 is the proven flow control. First a 1-min mw.q probe; fall
    # back to the slower but stage-2-proven mw.l if mw.q is unsupported.
    s.close()
    import os as _os
    TG = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                      "transfer_gz.py")
    print("=== probing mw.q support (240 B) ===", flush=True)
    r = subprocess.run(
        ["python3", "-u", TG, "/tmp/smoke.cpio.gz", f"{STAGE_ADDR:x}",
         "--word", "q", "--window", "2"],
        capture_output=True, text=True, timeout=600)
    print(r.stdout[-600:], flush=True)
    word = "q" if r.returncode == 0 else "l"
    if r.returncode != 0:
        print("mw.q probe FAILED — falling back to mw.l (slow, ~3 h)", flush=True)
    print(f"=== transferring image via mw.{word} pipeline (window 2) ===", flush=True)
    r = subprocess.run(
        ["python3", "-u", TG, IMG, f"{STAGE_ADDR:x}",
         "--word", word, "--chunk", "65536", "--window", "2"],
        capture_output=True, text=True, timeout=21600)
    print(r.stdout[-2000:], flush=True)
    print(r.stderr[-500:], flush=True)
    if r.returncode != 0:
        print("FATAL: transfer failed", flush=True)
        return 1

    s = open_port()
    if not catch(s, 30, "post-transfer"):
        return 1

    # 3. erase the whole system partition
    out = cmd(s, "store erase partition system", 300)
    # 4. write the whole image
    out = cmd(s, f"store write system {STAGE_ADDR:x} 0 {size:x}", 300)
    # 5. read back into a second staging area + crc32
    out = cmd(s, f"store read system {VERIFY_ADDR:x} 0 {size:x}", 300)
    out = cmd(s, f"crc32 {VERIFY_ADDR:x} {size:x}", 30)
    m = re.findall(r"==> ([0-9a-f]{8})", out)
    got = m[-1] if m else "????????"
    print(f"crc32 device={got} want={img_crc}", flush=True)
    if got != img_crc:
        print("FATAL: NAND readback crc mismatch", flush=True)
        return 1
    print("=== NAND image verified — booting recovery for the mount test ===", flush=True)

    # 6. recovery + THE mount test (mkdir + devtmpfs this time)
    if not boot_recovery_and_probe(s):
        print("FATAL: no recovery shell", flush=True)
        return 1
    out = cmd(s, "mount -t devtmpfs devtmpfs /dev 2>&1; mkdir -p /mnt/sys; "
                 "mount -t squashfs /dev/mtdblock4 /mnt/sys 2>&1; "
                 "ls /mnt/sys/bin/dd >/dev/null 2>&1 && echo MNT-OK || echo MNT-FAIL", 40)
    if "\nMNT-OK" not in out:
        print("VERDICT: MNT-FAIL after full store write", flush=True)
        return 2
    print("VERDICT: MNT-OK — gzip image mounts on the recovery kernel!", flush=True)

    # 7. kernel-side full readback md5
    out = cmd(s, f"/mnt/sys/bin/dd if=/dev/mtdblock4 bs=4096 count={size//4096} "
                 "2>/dev/null | /mnt/sys/bin/md5sum", 120)
    m = re.search(r"([0-9a-f]{32})", out)
    rb = m.group(1) if m else "none"
    print(f"kernel readback md5 = {rb} (want {IMG_MD5})", flush=True)
    if rb != IMG_MD5:
        print("FATAL: kernel readback mismatch", flush=True)
        return 1

    cmd(s, "sync", 15)
    cmd(s, "reboot", 10)
    print("=== rebooted to stock — the v5 image (static dropbear :2222) should boot ===", flush=True)
    return 0


sys.exit(main())
