#!/bin/sh
# TAKT persistence block (Solovei project, 2027-01-01) — v3.2 (overlay edit)
# Runs at every stock boot via the hook appended to /system/usr/bin/start_wifi_bt.sh
# NOTE: stock sh has NO [ and NO test — all conditionals use the `if ! cat` idiom
LOG=/cache/takt-start.log
{
echo "=== takt-start boot, uptime $(cat /proc/uptime 2>/dev/null)"
mkdir -p /root/.ssh /cache/ai-speaker
cat /system/etc/takt/authorized_keys > /root/.ssh/authorized_keys 2>/dev/null
chmod 700 /root/.ssh 2>/dev/null
chmod 600 /root/.ssh/authorized_keys 2>/dev/null
if ! cat /etc/passwd >/dev/null 2>&1; then
  echo 'root:x:0:0:root:/root:/bin/sh' > /etc/passwd 2>/dev/null
  echo "passwd created rc=$?"
fi
if ! cat /etc/shells >/dev/null 2>&1; then
  { echo /bin/sh; echo /system/bin/sh; } > /etc/shells 2>/dev/null
  echo "shells created rc=$?"
fi
LD_LIBRARY_PATH=/system/lib /system/usr/bin/dropbear -r /system/etc/takt/takt_hostkey -s -p 2222
echo "dropbear rc=$?"
/system/bin/killall -9 process_manager cast_shell crash_uploader iot_audio_capture update_engine 2>/dev/null
/system/bin/mount --bind /system/bin/true /bin/mi_ota_service 2>/dev/null
/system/bin/mount --bind /system/bin/true /chrome/update_engine 2>/dev/null
rm -f /data/ota.zip /cache/ota.zip 2>/dev/null
echo "ota blocked: mi_ota_service + update_engine"

# process_manager & co start AFTER this hook — kill them again, forever (background)
(
while true; do
  sleep 30
  /system/bin/killall -9 process_manager cast_shell crash_uploader iot_audio_capture update_engine 2>/dev/null
done
) &
echo "cast-killer loop started"

# after killing the cast stack the amp is muted (process_manager owned SPK unmute)
amixer sset "SPK unmute" unmute >/dev/null 2>&1
amixer sset "Factory" 85% >/dev/null 2>&1
amixer sset "Master" 100% >/dev/null 2>&1
echo "amp unmuted, Factory 85%, Master 100%"

# pacat shim: no PulseAudio on this device — translate to aplay (voice + radio)
if ! cat /bin/pacat >/dev/null 2>&1; then
  cat > /bin/pacat <<XEOF
#!/bin/sh
A=""
P=""
for a in "$@"; do
  case "$P" in
    f) A="$A -f S16_LE"; P=""; continue;;
    r) A="$A -r $a"; P=""; continue;;
    c) A="$A -c $a"; P=""; continue;;
    d) P=""; continue;;
  esac
  case "$a" in
    -f) P=f;;
    -r) P=r;;
    -c) P=c;;
    -d) P=d;;
    --raw|-q|-v|-n|--volume*) ;;
    --format=s16le|--format=S16LE|--format=s16*) A="$A -f S16_LE";;
    --rate=*) A="$A -r ${a#--rate=}";;
    --channels=*) A="$A -c ${a#--channels=}";;
    *) A="$A $a";;
  esac
done
exec /bin/aplay.real $A
XEOF
  chmod 755 /bin/pacat 2>/dev/null
  echo "pacat shim installed"
fi

# aplay shim: stock aplay lacks --raw (agent voice playback dies -> broken pipe)
if ! cat /bin/aplay.real >/dev/null 2>&1; then
  mv /bin/aplay /bin/aplay.real 2>/dev/null
  cat > /bin/aplay <<XEOF
#!/bin/sh
case "$1" in
  --raw) shift; exec /bin/aplay.real -t raw "$@";;
  *) exec /bin/aplay.real "$@";;
esac
XEOF
  chmod 755 /bin/aplay 2>/dev/null
  echo "aplay shim installed"
fi

# arecord must stay a REAL record-capable binary: stock /bin/arecord is a symlink
# to aplay, and once aplay becomes the shim, every capture call runs aplay in
# playback mode -> instant exit -> agent mic loop "read ended: EOF". aplay.real
# picks record vs play by the argv[0] name ("arecord" substring), so a plain
# copy works. Self-healing: run at every boot (cheap 59 KB copy).
rm -f /bin/arecord 2>/dev/null
if cat /bin/aplay.real >/dev/null 2>&1; then
  cp /bin/aplay.real /bin/arecord 2>/dev/null
  chmod 755 /bin/arecord 2>/dev/null
  echo "arecord real binary ensured"
fi

# TAKT agent autostart: flasher canonical path first, early-boot /cache fallback
AGT1=/data/ai-speaker/ai-speaker-agent
AGT2=/cache/ai-speaker/ai-speaker-agent-linux-arm64
if ls "$AGT1" >/dev/null 2>&1; then
  cd /data/ai-speaker
  "$AGT1" -web :8080 &
  echo "agent started from $AGT1"
elif ls "$AGT2" >/dev/null 2>&1; then
  cd /cache/ai-speaker
  "$AGT2" -web :8080 &
  echo "agent started from $AGT2"
fi
} >> "$LOG" 2>&1
