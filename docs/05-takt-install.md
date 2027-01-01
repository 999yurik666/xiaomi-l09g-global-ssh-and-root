# 05. Установка TAKT v0.2.4 и провайдера

## Проверка SSH

После прошивки колонка сама поднимется на Wi-Fi и запустит dropbear:

```bash
ssh -p 2222 -i ~/.ssh/l09g_global_ecdsa root@<ip>
tail -12 /cache/takt-start.log      # ждём "dropbear rc=0"
```

## takt-flasher

Скачать [релиз v0.2.4](https://github.com/Pavel-Danilin/takt-speaker/releases) (проверить
SHA256SUMS), рядом с флешером положить `ai-speaker-agent-linux-arm64` и
`takt-kws-global-arm64.tar.gz` (именно global-пакет!). Затем:

```bash
./takt-flasher -flash <ip> -port 2222 \
  -bin ./ai-speaker-agent-linux-arm64 -mode standalone
```

Флешер: зальёт агента в `/data/ai-speaker/` (по SSH-pipe, MD5-проверка), развернёт KWS,
остановит стоковые voice-сервисы и запустит агента. Панель: `http://<ip>:8080`.

> Флешер **не ставит автозапуск на Global** (расчитан на хук в образе — он у нас в
> takt-start.sh). Имя бинаря у флешера `ai-speaker-agent` — пропишите этот путь в хуке
> (или поправьте takt-start.sh через overlay, см. 06).

## Провайдер

В панели `http://<ip>:8080` выбрать провайдера. Проверено:

- **Gemini Live** (`gemini-4-live`): из РФ напрямую не ходит — нужен SOCKS5. URL прокси
  кладётся в `/data/ai-speaker/proxy.url` (одна строка, `chmod 600`; секрет — не
  хранить нигде кроме колонки). После записи прокси перезапустить агента.
- **OpenRouter / GigaChat-2** — без прокси (GigaChat работает из РФ нативно).

Перезапуск агента по SSH (важно: `nohup … &` переживает закрытие сессии):

```bash
/system/bin/killall -9 ai-speaker-agent
cd /data/ai-speaker && nohup ./ai-speaker-agent -web :8080 > agent.out 2>&1 &
```

Проверить, что слушает: `grep 1F90 /proc/net/tcp6` (8080 в hex) или открыть панель.

## Голосовой тест

- **Включите аппаратный микрофонный свитч** (в логе агента видно
  `hardware mic switch is MUTED` — частая причина «молчит»).
- Wake word по умолчанию — из конфига; KWS sherpa подхватывает 6 фраз.
