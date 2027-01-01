"""Stage W3: one-shot wifi setup. Cold-catch U-Boot, boot recovery with
ubi.mtd=7 (kernel auto-attaches the data partition), then:

  1. mount /proc, /dev, and mtdblock4 (our system image = full toolset)
  2. dump the STOCK RAMDISK (mtd3 boot) and grep its init.rc files for the
     exact path where the firmware reads the wifi config
  3. mount ubi volumes, list the data/cache trees
  4. write wpa_supplicant.conf with YOUR_SSID to the path found in the ramdisk
     (and to the standard /misc/wifi locations as a fallback)
  5. sync, reboot to stock

The wifi password is passed as argv[1] and never written into this file.
"""
import serial, time, sys, re

PORT = "/dev/cu.usbserial-1130"
PROMPT = b"axg_s420_v1_gva#"
COUNTDOWN = b"stop autoboot"

BOOTARGS = ("rdinit=/bin/sh ubi.mtd=7 console=ttyS0,115200 "
            "no_console_suspend earlycon=aml_uart,0xff803000 loglevel=7")


def open_port():
    s = serial.Serial(PORT, 115200, timeout=0.2, exclusive=True)
    s.setDTR(False)
    s.setRTS(False)
    return s


def cmd(s, c, wait=40, maxlen=3000):
    s.reset_input_buffer()
    s.write((c + "\r").encode())
    raw = b""
    end = time.time() + wait
    while time.time() < end:
        d = s.read(4096)
        if d:
            raw += d
        if c.encode() in raw and raw.rstrip().endswith(b"#"):
            break
    print(f"$ {c}", flush=True)
    out = raw.decode("utf-8", "replace")
    print(out[-maxlen:], flush=True)
    print("---", flush=True)
    return out


def hardened_prompt(tail):
    return tail.rstrip().endswith(PROMPT) and tail.count(PROMPT) >= 1


def catch(s, timeout, tag):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        s.write(b"\r")
        d = s.read(1024)
        if d:
            buf = buf[-8192:] + d
            if COUNTDOWN in buf[-1200:]:
                s.write(b"\r")
            elif hardened_prompt(buf[-600:]):
                print(f"[{tag}] prompt caught after {time.time()-t0:.0f}s", flush=True)
                return True
        time.sleep(0.05)
    print(f"[{tag}] NOT caught", flush=True)
    return False


def boot_recovery(s, bootargs):
    cmd(s, "setenv bootargs " + bootargs)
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
    s.reset_input_buffer()
    s.write(b"\recho ZZ-PROBE\r")
    time.sleep(1.2)
    resp = b""
    end = time.time() + 8
    while time.time() < end:
        d = s.read(4096)
        if d:
            resp += d
        if b"ZZ-PROBE" in resp and resp.rstrip().endswith(b"#"):
            return True
    return False


def main():
    if len(sys.argv) < 2:
        print("usage: uboot_wifi_setup.py <wifi_password>")
        return 1
    wpass = sys.argv[1]

    s = open_port()
    time.sleep(0.8)
    s.reset_input_buffer()
    print("=== waiting for U-Boot (power-cycle when ready) ===", flush=True)
    if not catch(s, 3600, "cold"):
        return 1
    time.sleep(1.0)
    if not boot_recovery(s, BOOTARGS):
        print("FATAL: no recovery shell", flush=True)
        return 1
    print("=== recovery shell LIVE (ubi.mtd=7) ===", flush=True)

    TB = "/mnt/sys/bin"  # full toolset from our system image
    cmd(s, "mkdir -p /proc /mnt/sys /mnt/data /mnt/cache2 /tmp/rd", 30)
    cmd(s, "mount -t proc proc /proc 2>&1; mount -t devtmpfs devtmpfs /dev 2>&1; "
           "mount -t squashfs /dev/mtdblock4 /mnt/sys 2>&1; "
           f"ls {TB}/dd >/dev/null 2>&1 && echo MNT-OK || echo MNT-FAIL", 30)

    # 2. how does the firmware start wpa_supplicant (and from which path)?
    cmd(s, "ls /mnt/sys/xbin 2>&1", 30)
    cmd(s, "ls /mnt/sys/bin/w* 2>&1", 30)
    out = cmd(s, f"{TB}/grep -rn 'wpa_supplicant' /mnt/sys/etc/init/ 2>/dev/null", 60, maxlen=4500)
    out = cmd(s, f"{TB}/grep -rn 'wpa_supplicant' /mnt/sys/etc/*.rc /mnt/sys/*.rc 2>/dev/null", 60, maxlen=4500)

    # 3. THE real ubi volume (ubi.mtd=7 attaches mtd7 as ubi0)
    cmd(s, "cat /proc/ubi 2>&1; ls /dev/ubi* 2>&1", 30)
    cmd(s, "mount -t ubifs ubi0_0 /mnt/data 2>&1; "
           f"{TB}/ls /mnt/sys/bin/dd >/dev/null 2>&1 && echo MNT-STILL-OK || echo MNT-GONE", 40)
    cmd(s, f"{TB}/df /mnt/data 2>&1", 40)
    cmd(s, f"{TB}/ls -laR /mnt/data 2>&1", 90, maxlen=4500)
    out = cmd(s, f"{TB}/grep -rln 'wifi\\|wpa' /mnt/data 2>/dev/null | {TB}/head -20", 60, maxlen=3000)

    # 4. write the wifi config onto the REAL volume
    cfg = ('ctrl_interface=/data/misc/wifi/sockets\\n'
           'update_config=1\\n'
           'network={\\n  ssid="YOUR_SSID"\\n  psk="%s"\\n  key_mgmt=WPA-PSK\\n}\\n') % wpass
    cmd(s, f"mkdir -p /mnt/data/misc/wifi /mnt/data/wifi; "
           f"{TB}/printf '%b' '{cfg}' > /mnt/data/misc/wifi/wpa_supplicant.conf; "
           f"{TB}/printf '%b' '{cfg}' > /mnt/data/wifi/wpa_supplicant.conf; "
           f"{TB}/cat /mnt/data/misc/wifi/wpa_supplicant.conf; "
           f"{TB}/ls -la /mnt/data/misc/wifi /mnt/data/wifi", 40)

    cmd(s, "sync; umount /mnt/data 2>/dev/null; umount /mnt/cache2 2>/dev/null; "
           "umount /mnt/sys 2>/dev/null; sync", 30)
    print("=== W3 DONE — rebooting to stock ===", flush=True)
    s.reset_input_buffer()
    s.write(b"reboot\r")
    return 0


sys.exit(main())
