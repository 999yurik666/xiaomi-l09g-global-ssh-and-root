# TAKT Speaker на глобальной Xiaomi L09G (AS09A) — полный путь через UART

Полная инструкция по установке [TAKT Speaker](https://github.com/Pavel-Danilin/takt-speaker)
на **глобальную** версию Xiaomi Mi Smart Speaker L09G (AS09A / Google Cast) —
от UART-пайки до работающего Gemini Live. Проверена на живой колонке 2027-01-01.

> У автора проекта для Global описан только финальный шаг (takt-flasher по SSH :2222).
> **Как получить этот SSH на Global — нигде не опубликовано.** Этот репозиторий закрывает пробел.

## Итог (что получает колонка)

- **SSH root на порту 2222** (статический dropbear v2026.94, только по ключам, переживает перезагрузку)
- **TAKT v0.2.4**: агент + глобальный KWS (wake word, sherpa-onnx), панель `http://<ip>:8080`
- **AI-провайдер** на выбор (Gemini Live — через SOCKS5-прокси с другого устройства)
- **OTA заблокирована** (mi_ota_service + update_engine)
- Всё автоматически при каждом включении; `/system` — overlay, поэтому **скриптовые правки делаются по SSH без перепрошивки**

## Структура

| Документ | Что внутри |
|---|---|
| [docs/01-uart-shell.md](docs/01-uart-shell.md) | Пайка UART, ловля U-Boot, recovery-шелл, **обязательный бэкап mtd4** |
| [docs/02-wifi.md](docs/02-wifi.md) | Wi-Fi без портала: wpa_supplicant.conf пишем в data-раздел через recovery |
| [docs/03-image-build.md](docs/03-image-build.md) | Сборка модифицированного образа: unsquash → правки → mksquashfs → флаг-патч |
| [docs/04-flash.md](docs/04-flash.md) | Трансфер ~12 МБ через mw.q (window=2) + полный `store write` + тройная верификация |
| [docs/05-takt-install.md](docs/05-takt-install.md) | takt-flasher v0.2.4, KWS, провайдер, автостарт |
| [docs/06-maintenance.md](docs/06-maintenance.md) | Жизнь после: overlay-трюк, SSH, особенности системы |
| [docs/07-audio-debug.md](docs/07-audio-debug.md) | «Колонка молчит»: разбор аудиотракта — семь слоёв от микрофона до PCM taktmix |
| [docs/08-handoff-central-updater.md](docs/08-handoff-central-updater.md) | Хэндофф агенту централизованного обновления RU + Global: инварианты, грабли, что нельзя трогать |
| [docs/lessons.md](docs/lessons.md) | Все грабли, на которые мы потратили десятки часов — читай ДО начала |

## Ключевые открытия (коротко)

1. **Стоковый `dropbearmulti` (v2016.74) невозможно запустить** ни копированием, ни через `dropbearmulti <cmd>` — вендорский multi сравнивает **полный путь argv[0]**, работают только вендорские симлинки. Решение: **свой статический dropbear** (подходит бинарник от SpeakerLab 1.2+, aarch64, без зависимостей). Современный dropbear к тому же понимает ed25519/ecdsa, а встроенный 2016.74 — нет.
2. **`/system` — overlayfs** (`upperdir=/cache/.system.overlay` на data-разделе): правка скриптов на живой системе **переживает перезагрузку**. Полный рефлеш нужен только для замены бинарей в squashfs-слое.
3. **Частичная запись в mtd4 убивает раздел** (OOB/ECC-несогласованность). Единственный безопасный писатель — U-Boot `store`: **erase всей партиции + write всего образа**.
4. Образ — **gzip-сквош** (xz не монтируется стоковым ядром), флаг-патч byte@0x19 `0x02→0x00`.
5. Трансфер по UART — только `mw.q` с **window=2** (echo-paced): U-Boot не имеет программного RX-буфера, окно >2 рвёт поток.
6. Stock sh **не имеет `[` и `test`** — все условия в хук-скриптах через идиому `if ! cat …`.

## Благодарности и источники

- [Pavel-Danilin/takt-speaker](https://github.com/Pavel-Danilin/takt-speaker) (v0.2.4, MIT) — сам TAKT, флешер, агент; метод root+SSH из SpeakerLab 1.0 ([Habr 1107780](https://habr.com/ru/articles/1107780/))
- [taktlab.ru](https://taktlab.ru/blog/l09g-ru-vs-global-uart/) — железная часть: UART J5 для Global, 3.3 В, предупреждение про nandwrite
- [SpeakerLab](https://habr.com/ru/articles/1126308/) — за метод «свой статический dropbear» и overlay-подход

## Лицензия

MIT. Пароли Wi-Fi, ключи и прокси в репозитории отсутствуют — используйте свои.
