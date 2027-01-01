# 02. Wi-Fi без портала

У глобальной колонки **нет веб-портала настройки**. В AP-режиме (`Mi Smart SpeakerXXXX,`)
открыты только Cast-порты (8008/8009/8012/8443/9000/10001) — настраивать предполагается
через Google Home. Нам это не нужно: **wpa_supplicant.conf пишем прямо в data-раздел**.

## Где живёт конфиг

Data-раздел — mtd7, том UBIFS с именем `cache`. В recovery он не смонтирован и
`ubiattach` там бесполезен (в recovery-ядре нет UBI). Трюк: **передаём ядро через
bootargs** — при загрузке с `ubi.mtd=7` ядро само приатачит mtd7 как ubi0:

```sh
setenv bootargs rdinit=/bin/sh ubi.mtd=7 console=ttyS0,115200 \
  no_console_suspend earlycon=aml_uart,0xff803000 loglevel=7
imgread kernel recovery 0x1080000
bootm 0x1080000
```

В recovery-шелле:

```sh
mkdir -p /proc /mnt/sys /mnt/data
mount -t proc proc /proc
mount -t devtmpfs devtmpfs /dev
mount -t squashfs /dev/mtdblock4 /mnt/sys
mount -t ubifs ubi0_0 /mnt/data        # том называется "cache"
```

Стоковый cast-стек читает Wi-Fi конфиг из `/data/misc/wifi/wpa_supplicant.conf`
(и дублирует в `/data/wifi/`). Пишем:

```
ctrl_interface=/data/misc/wifi/sockets
update_config=1

network={
  ssid="YOUR_SSID"
  psk="ВАШ_ПАРОЛЬ"
  key_mgmt=WPA-PSK
}
```

Скрипт `scripts/uboot_wifi_setup.py` делает всё автоматически (пароль передаётся
аргументом и **не хранится нигде, кроме самого конфига на колонке**).

После `sync; umount; reboot` — колонка поднимается на вашем Wi-Fi.
Найти её: `arp -a | grep -i 4C:C6:4C` (MAC начинается с 4C:C6:4C) или скан /24.

## Если колонка раздаёт AP, а Wi-Fi ещё не писали

- Портал на 80/443/8080/8443 — **закрыт** (проверено). Не тратьте время.
- macOS **не может** присоединиться к AP программно: TCC режет SSID даже с выданными
  правами Local Network/Location для не-приложений. Не повторяйте — проверено.
- Сканер портов из-под питона-песочницы: не более ~50 потоков, либо беспотоковый
  вариант на `connect_ex + select` (иначе `can't start new thread`).
