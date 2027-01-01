# 03. Сборка модифицированного образа system

## Распаковка вендорского образа

Образ mtd4 — **squashfs 4.0, gzip** (вендорский — xz, но стоковое ядро монтирует только
наш gzip; xz-пересобранный не монтируется НИ на одном ядре устройства — не повторяйте).

```bash
unsquashfs -d sys_root vendor-mtd4.bin        # squashfs-tools >= 4.6 (brew install squashfs)
cp -a sys_root sys_new                        # правим копию
```

## Что меняем (минимум)

### 1. Хук автозапуска

`usr/bin/start_wifi_bt.sh` — вызывается стоком при каждой загрузке. В начало добавляем:

```sh
/bin/sh /system/etc/takt/takt-start.sh &
```

### 2. `etc/takt/takt-start.sh` — весь наш автозапуск

```sh
#!/bin/sh
# ВАЖНО: в stock sh НЕТ [ и NO test (rc=127) — условия только через `if ! cat`
LOG=/cache/takt-start.log
{
echo "=== takt-start boot, uptime $(cat /proc/uptime 2>/dev/null)"
mkdir -p /root/.ssh /cache/ai-speaker
cat /system/etc/takt/authorized_keys > /root/.ssh/authorized_keys 2>/dev/null
chmod 700 /root/.ssh 2>/dev/null
chmod 600 /root/.ssh/authorized_keys 2>/dev/null
if ! cat /etc/passwd >/dev/null 2>&1; then      # в стоке нет /etc/passwd!
  echo 'root:x:0:0:root:/root:/bin/sh' > /etc/passwd 2>/dev/null
fi
if ! cat /etc/shells >/dev/null 2>&1; then
  { echo /bin/sh; echo /system/bin/sh; } > /etc/shells 2>/dev/null
fi
# статический dropbear, только по ключам
LD_LIBRARY_PATH=/system/lib /system/usr/bin/dropbear -r /system/etc/takt/takt_hostkey -s -p 2222
echo "dropbear rc=$?"
# блок OTA (автора + усиление)
/system/bin/killall -9 update_engine 2>/dev/null
/system/bin/mount --bind /system/bin/true /bin/mi_ota_service 2>/dev/null
/system/bin/mount --bind /system/bin/true /chrome/update_engine 2>/dev/null
rm -f /data/ota.zip /cache/ota.zip 2>/dev/null
# агент TAKT (кладёт takt-flasher позже)
AGT=/data/ai-speaker/ai-speaker-agent
if ls "$AGT" >/dev/null 2>&1; then
  cd /data/ai-speaker && "$AGT" -web :8080 &
fi
} >> "$LOG" 2>&1
```

### 3. Dropbear — свой статический

**Стоковый `dropbearmulti` не запустить никак** (см. lessons.md): вендорский multi-call
сравнивает **полный argv[0]** — копии `/tmp/dropbear` печатают usage и выходят, форма
`dropbearmulti dropbear` тоже не работает; работают только вендорские симлинки
(`/system/usr/bin/{ssh,sshd,scp,sshd_keys} -> dropbearmulti`).

Решение — **свой статический aarch64 dropbear**. Подходит бинарник из SpeakerLab 1.2+
(например с RU-колонки того же семейства: `/opt/speakerlab/bin/dropbear`, 416 КБ,
ELF aarch64, statically linked — проверен на этом же железе):

```bash
cp dropbear-lab sys_new/usr/bin/dropbear && chmod 755 sys_new/usr/bin/dropbear
```

Хост-ключ: сгенерировать негде (на колонке keygen-а нет), поэтому готовый **ed25519
dropbear-блоб** кладём в образ (`etc/takt/takt_hostkey`, chmod 600). Блоб выглядит как
бинарник, начинающийся с `00 00 00 0b "ssh-ed25519"`. Сгенерировать можно на любой
машине с dropbearkey той же архитектуры или переиспользовать существующий.

`etc/takt/authorized_keys` — ваши публичные ключи (chmod 644, владелец root).

### 4. `/etc/passwd` и `/etc/shells` — в стоке их НЕТ

Без passwd dropbear не смапит uid 0 → root и не пустит. Кладём в образ И создаём
на лету в takt-start.sh (на случай если runtime `/etc` — ramdisk):

```
root:x:0:0:root:/root:/bin/sh
```

## Сборка

```bash
mksquashfs sys_new new-system.squashfs \
  -comp gzip -b 131072 -noappend -no-xattrs -no-progress -all-root
```

Затем **флаг-патч**: у mksquashfs 4.7.x флаги получаются `0x…02c0`, а вендор — `0x00c0`.
Клиринг байта по смещению 0x19 (`0x02 → 0x00`) сбрасывает бит UNCOMPRESSED_IDS.
(Ядро читает только биты 0–7, так что итог `0x…00c0` для него неотличим от вендорского.)

```python
import struct
d = bytearray(open('new-system.squashfs','rb').read())
flags = struct.unpack_from('<I', d, 0x18)[0]
if flags & 0x0200:
    d[0x19] = 0
open('new-system.squashfs','wb').write(bytes(d))
```

Выровнять размер на 4096 (паддинг нулями безопасен — у squashfs нет контрольной суммы
всего образа). Проверить: `md5`, `crc32` — они пойдут в верификацию прошивки.
