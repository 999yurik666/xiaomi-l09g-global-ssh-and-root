# 07. «Колонка молчит»: полный разбор аудиотракта Global

Классическая ситуация: прошивка встала, агент жив, панель отвечает, Gemini отвечает
(в логе `dialog cost=0.xx RUB, outA=xxx`) — **а звука нет**. У нас ушло полдня на поиск
семи независимых поломок подряд. Вот они все, по слоям.

## Слой 0. Микрофон

Аппаратный свитч микрофона (MUTE) — в логе агента видно
`hardware mic switch is MUTED (SW_MICROPHONE_INSERT=0)`.
Текущее состояние: `/api/status` → `mic_hw_muted`.

## Слой 1. Wake-фраза

Каталог фраз **зависит от пакета KWS** (смотрится в `/api/status` → `wake_phrases_catalog`):

- Global-пакет: «Эй, железяка», «Окей, Такт», «Шеф, приём», «Слушай, Леда», «Маруся, подвинься»
- RU-пакет: «Соловей» и др.

Фраза из чужого каталога **никогда не сработает** — ASR исправно транскрибирует
(в логе `no-match chars=NN raw="..."`), но матчер знает только свои. Лечится сменой
`wake_word` в конфиге на фразу из каталога.

## Слой 2. Провайдер: «quota exceeded» — не всегда квота

```
[gemini] ws closed code=1011 text="You exceeded your current quota..."
```

Прежде чем винить ключ — **исключи всё остальное**:

1. Ключ действительно тот? (`provider_keys.gemini_live` vs `api_key` — панель синхронизирует их)
2. Прокси пропускает? На VPS-socks сервере с ACL **читай лог демона** (у Dante —
   `journalctl | grep sockd`): если видишь `pass(1) ... user@IP -> generativelanguage...443` —
   туннель РАБОТАЛ, и запрос дошёл до Google. Замечание: `curl --proxy` с самой колонки
   может давать вводящий в заблуждение `SOCKS5 error 2` — доверяй логу демона, а не curl.
3. **Билд агента.** У нас один и тот же ключ+прокси+конфиг: билд v0.2.4 получал отказ квоты,
   а более старый билд (с RU-колонки) проходил и платил за диалоги. Причина не установлена
   (вероятно, v0.2.4 изменил модель/параметры Live-запроса, недоступные на free tier).
   Диагностика за 10 минут: положи рядом второй билд и сравни — A/B тест бинарников.

## Слой 3. Cast-стек держит аудио

Стоковые `process_manager`, `cast_shell`, `iot_audio_capture` держат ALSA-устройство
и **кнопку размьюта усилителя**. Их надо гасить при каждой загрузке (флешер делает это
один раз, при установке!):

```sh
/system/bin/killall -9 process_manager cast_shell crash_uploader iot_audio_capture update_engine
```

⚠️ Побочный эффект: process_manager был тем, кто дёргал `SPK unmute` — после его смерти
**усилитель замьючен**. Размьють руками:

```sh
amixer sset "SPK unmute" unmute   # pswitch: [on] = звук есть
amixer sset "Factory" 85%         # РЕАЛЬНАЯ громкость усилителя
amixer sset "Master" 100%         # софтвол агента
```

## Слой 4. `aplay --raw` не существует

Бинарь агента играет голос командой вида `aplay --raw -f S16_LE -r 24000 -c 1 ...`.
Стоковый aplay на Global **не знает флаг `--raw`** → мгновенный выход → у агента
`voice write err: write |1: broken pipe` → тишина. (Рабочая форма: `-t raw`.)

Фикс — шим `/bin/aplay` (настоящий бинарь уезжает в `/bin/aplay.real`; `/bin` —
симлинк на `/system/bin`, т.е. overlay — правка переживает ребут, хук пересоздаёт
шим только для самовосстановления на свежих прошивках). ⚠️ Побочный эффект шима —
см. Слой 7: он ломает `/bin/arecord`:

```sh
#!/bin/sh
case "$1" in
  --raw) shift; exec /bin/aplay.real -t raw "$@";;
  *) exec /bin/aplay.real "$@";;
esac
```

## Слой 5. Нет PulseAudio → нет pacat

Радио и часть путей воспроизведения идут через `pacat`/`pactl` (PulseAudio). На Global
PA нет вообще — те же симптомы. Аналогичный шим `/bin/pacat` транслирует флаги
(`--raw`, `-f s16le`, `--rate=N`, `--channels=N`) в aplay.

## Слой 6. PCM `taktmix` — тот самый финальный блокер

Агент играет в **именованный PCM**: `aplay -D taktmix -f S16_LE -r 24000 -c 1 -t raw -q`.
`taktmix` — это кастомный микшер из asound.conf **другой колонки** (RU). На Global его
нет → `Unknown PCM taktmix` → смерть плеера. Диагностируется только логированием аргументов
и stderr (шим-обёртки пишут в `/tmp/shim.log`).

Фикс — дописать в `/etc/asound.conf` (на Global `/etc → /system/etc`, overlay —
правка переживает перезагрузку):

```
pcm.taktmix_dmix {
  type dmix
  ipc_key 28119
  slave {
    pcm "hw:AMLAUGESOUND,2"   # TAS5805, выход на усилитель
    rate 48000
    channels 2
    format S32_LE
  }
}
pcm.taktmix {
  type plug
  slave.pcm "taktmix_dmix"
}
```

Цепочка выхода целиком: `default → master → spkr_raw → factory_volume → hw:AMLAUGESOUND,2`.

## Слой 7. Сломанный arecord: агент не слышит («arecord started → read ended: EOF»)

Зеркальная поломка playback-слоёв, со стороны ЗАХВАТА. Вендорский `/bin/arecord` —
симлинк на `/bin/aplay`. Как только aplay заменён шимом (Слой 4), каждый запуск
arecord выполняет aplay.real в **режиме проигрывания** → мгновенный выход → агент
циклит раз в секунду:

```
[audio] arecord started (dev=hw:AMLAUGESOUND,5 S32_LE 8ch ...)
[audio] arecord read ended: EOF
```

Самая коварная часть: **твои собственные тесты захвата идут через тот же сломанный
шим** — `arecord -d 2` завершается за 0 секунд с пустым stderr, и кажется, что
«SoC capture wedged, лечится только ребутом». Ребут не помогает (шим в overlay и
переживает загрузку). Честный тест:

```sh
cp /bin/aplay.real /data/ai-speaker/arecord.real   # режим выбирается по argv[0]
chmod 755 /data/ai-speaker/arecord.real
LD_LIBRARY_PATH=/system/lib /data/ai-speaker/arecord.real \
  -D hw:AMLAUGESOUND,5 -f S32_LE -r 16000 -c 8 -d 2 /data/cap.wav
# took 2s + файл с данными = устройство ЗДОРОВО, сломан только arecord-путь
```

Нюансы: `/tmp` смонтирован **noexec** («permission denied» даже с +x — тестируй из
/data); вендорский `ln` молча не срабатывает — используй `cp`.

Фикс (переживает ребут, `/bin` → `/system/bin` overlay):

```sh
rm -f /bin/arecord && cp /bin/aplay.real /bin/arecord && chmod 755 /bin/arecord
```

aplay.real выбирает запись/проигрывание по подстроке «arecord» в argv[0], поэтому
простая копия работает. В хуке v3.2 этот фикс самовосстанавливающийся (каждый бут).

## Как отлаживать (порядок)

1. `/api/status` — mic_hw_muted, kws_ready, provider.
2. Лог агента: `MATCH`, `live session started`, `cost=`, `voice write err`,
   цикл `arecord started / read ended: EOF` (= Слой 7).
3. **Тестируй звук из ФАЙЛОВ, не через пайп** (`head -c N /dev/urandom | aplay` рвётся
   на EOF и молчит — ложноотрицательный результат). Сгенерируй wav и `aplay -D <pcm> file`.
4. Шимы с логом в `/tmp/shim.log` — увидишь точные аргументы и ошибку ALSA.
   (Помни: сам arecord через шим не ходит — проверь Слой 7 отдельно.)
5. Поднимайся по слоям: mic → wake → provider → cast → aplay → pacat → named PCM →
   arecord/захват.
