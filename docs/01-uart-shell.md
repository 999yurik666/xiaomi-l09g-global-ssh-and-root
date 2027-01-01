# 01. UART: пайка, U-Boot, recovery-шелл, бэкап

## Железо

- Глобальная L09G: UART на разъёме **J5** — **TX, RX, GND, 3.3 В логика, НЕ подключать питание адаптера**.
  115200 8N1. (У RU-версии — USB-тестпойнты TP39/TP40/TP88, см. taktlab.)
- Адаптер: любой USB-UART на 3.3 В (CH340G подходит). Порт на Mac: `/dev/cu.usbserial-*`.
- Схема и фото плат: [taktlab.ru/blog/l09g-ru-vs-global-uart](https://taktlab.ru/blog/l09g-ru-vs-global-uart/).

## Карта разделов NAND (Global)

```
mtd0 bootloader   2M
mtd1 tpl          8M
mtd2 recovery    10M     <- его ядро + ramdisk = наша рабочая среда
mtd3 boot        12M     <- стоковое ядро; ramdisk ЗАШИФРОВАН, не трогать
mtd4 system      16M     <- ЦЕЛЬ: squashfs-образ, сюда пишем свой
mtd5 chrome      68M     <- cast-стек (cast_shell, update_engine, process_manager)
mtd6 factory      4M
mtd7 data       130M     <- UBIFS "cache"; сюда падают /cache и /data
```

## Ловля U-Boot

U-Boot 2015.01 (`axg_s420_v1_gva#`), `bootdelay=1` (счётчик 1 секунда!).

1. Колонка **выключена** (питание вынуто), терминал/скрипт уже слушает порт.
2. Втыкаем питание — в первую секунду жмём Enter/пишем `\r`.
3. Приглашение = конец счётчика `stop autoboot`.

Скрипт `scripts/stock_listen.py` — просто слушает консоль N секунд (диагностика загрузки).

**Ловушка:** после `reboot` из recovery ядро перезагружается **мимо U-Boot** (warm reboot) —
ловится только **холодный** power-cycle. Все скрипты ждут именно его (окно 1 час).

## Recovery-шелл — рабочий вход

Стоковое ядро шифрует kernel/ramdisk секции — их не разобрать и не подменить (TEE-проверки
R-2048 на bootm: любое изменение boot-образа ловится, а патч U-Boot детектируется третьей
проверкой). **Но recovery-образ не трогаем вовсе** — просто грузим его с нашим cmdline:

```sh
setenv bootargs root=/dev/mtdblock4 rootfstype=squashfs rootwait rdinit=/bin/sh \
  console=ttyS0,115200 no_console_suspend earlycon=aml_uart,0xff803000 loglevel=7
imgread kernel recovery 0x1080000
bootm 0x1080000
```

Получаем busybox sh как PID 1. `rdinit=/bin/sh` работает именно с recovery-образом:
в **стоковом boot-ramdisk** `/bin/sh` отсутствует (паника `error -2`, безвредная —
watchdog перезагрузит в сток).

Первым делом в шелле:

```sh
mkdir -p /proc /mnt/sys /mnt/data
mount -t proc proc /proc
mount -t devtmpfs devtmpfs /dev          # без этого нет /dev/mtdblock*
mount -t squashfs /dev/mtdblock4 /mnt/sys   # наш образ = набор утилит
ls /mnt/sys/bin/dd && echo MNT-OK
```

Важно: в recovery-toolbox **нет** `grep`, `head`, `test`, `[`, `dd`, `base64`, `md5sum` —
все утилиты берём абсолютными путями из `/mnt/sys/bin/` (полный cast-набор) или `/bin/`.

## БЭКПАП mtd4 — обязательно до любых записей

16 МБ по UART (~2 КБ/с) — час-полтора, но это ваша страховка. Схема: 8 кусков по 2 МБ,
каждый через `nand read <addr> <off> <size>` + `md.b`-дамп? **Нет** — надёжнее через
запущенный шелл: `/mnt/sys/bin/dd if=/dev/mtdblock4 bs=4096 | gzip | base64` по сегментам
с контрольными суммами (см. `docs/lessons.md`, пункт про push-протокол).

Мой бэкап лежит отдельно и проверен: `md5 c77c1aa806b6687f6616cf94aed9817c` (вендорский образ).

> ⚠️ Никогда не пишите в NAND через busybox `nandwrite`/`flash_erase` из шелла —
> портит OOB/ECC. Писатель — только U-Boot `store` (см. 04-flash.md).
