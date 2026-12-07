# anomaly-detector

![CI](https://github.com/Lepross/anomaly-detector/actions/workflows/ci.yml/badge.svg)

Лёгкий детектор аномалий для метрик Prometheus. Он забирает историю метрик из Prometheus, для каждой считает «коридор нормы» устойчивой статистикой (MAD или EWMA) и публикует результат как собственные Prometheus-метрики. Модели не обучаются, зависимостей мало (`numpy`, `requests`, `prometheus-client`, `pyyaml`), поэтому проект спокойно живёт на Raspberry Pi.

Что получается на выходе:

- метрики `anomaly_score`, `anomaly_value`, `anomaly_expected_low/high`, `anomaly_active`, которые удобно рисовать в Grafana (значение на фоне коридора нормы);
- журнал событий `events.jsonl` со строками `start` и `end` для каждой подтверждённой аномалии;
- набор правил для 7 системных метрик из `node_exporter` (CPU, память, load, диск, сеть, переключения контекста, температура), которые можно расширять в конфиге.

## Как это работает

```
node-exporter ──► Prometheus ◄──── query_range ──── detector ──► :8000/metrics
   (:9100)         (:9090)                         (этот проект)   anomaly_*  ──► scrape обратно в Prometheus
                                                        │
                                                        └──► events.jsonl  (start / end)
```

Каждые `interval_seconds` (по умолчанию 15 с) для каждой метрики из конфига:

1. Запрашивается окно истории `window_minutes` (по умолчанию 90 минут) через `query_range`. Одна метрика может дать несколько рядов (по лейблам), каждый проверяется отдельно.
2. Если точек меньше `min_history + smooth`, детектор молчит. Это защита от ложных тревог на старте.
3. Текущим значением считается **медиана последних `smooth` точек**, поэтому одиночный всплеск аномалией не становится.
4. Остальная часть окна считается историей. По ней алгоритм (`baseline`) выдаёт пару «центр, масштаб».
5. Масштаб ограничивается снизу: `max(scale, abs_floor, rel_floor · |center|)`. Без этого на плоских метриках (например, нулевая нагрузка на диск) любой шум стал бы аномалией.
6. Считается `score = (значение − центр) / масштаб` и коридор `центр ± threshold · масштаб`. Точка аномальная, если `score` вышел за порог в разрешённую сторону (`direction`).
7. Аномалия становится **активной** только после `for_points` проверок подряд. В этот момент пишется событие `start`, а при возврате в норму событие `end`.

Если метрики нет в Prometheus (например, `node_hwmon_temp_celsius` на машине без датчиков), запрос вернёт пустой результат, и эта проверка просто ничего не публикует.

## Алгоритмы

| Имя в конфиге | Центр | Масштаб | Когда выбирать |
|---|---|---|---|
| `mad` | медиана истории | `1.4826 · MAD` (приведено к σ нормального распределения) | устойчив к выбросам в прошлом окне; хороший выбор по умолчанию |
| `ewma` | экспоненциальное скользящее среднее (`alpha`, по умолчанию 0.05) | корень из экспоненциальной дисперсии | быстрее следует за медленным трендом, например `load1` |

В `ewma` первые 30 точек используются для «прогрева» устойчивыми оценками (медиана и MAD), а дальше выбросы дальше 3σ обрезаются (winsorizing), чтобы аномалия не «учила» baseline под себя.

## Быстрый старт

Нужны Linux, Docker с Compose v2 и Python 3.

```bash
git clone https://github.com/Lepross/anomaly-detector.git
cd anomaly-detector

# 1. Prometheus (:9090) и node-exporter (:9100)
docker compose up -d

# 2. Окружение детектора
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 3. Локальный конфиг: события пишем в текущую папку
sed 's|^events_file:.*|events_file: events.jsonl|' detector/config.yaml > config.local.yaml

# 4. Запуск (из корня репозитория)
.venv/bin/python -m detector.main --config config.local.yaml
```

Проверка в соседнем терминале:

```bash
curl -s localhost:8000/metrics | grep '^anomaly_'
```

Если в Prometheus уже есть история, детектор начнёт работать сразу. На свежем стенде нужно подождать около 16 минут, пока наберётся `min_history + smooth` точек по 15 секунд, до этого метрики `anomaly_*` не появятся.

В Prometheus (`http://localhost:9090`) можно посмотреть `anomaly_score` и `anomaly_active`. Для Grafana: рисуй `anomaly_value{metric="cpu_busy"}` вместе с `anomaly_expected_low` и `anomaly_expected_high`, получится график с полосой нормы.

> `node-exporter` в `docker-compose.yml` запускается с `network_mode: host`, это работает на Linux. В Docker Desktop (macOS, Windows) поведение другое, и compose-файл потребует правок.

## Метрики детектора

Все метрики имеют лейблы `metric` (имя из конфига) и `series` (лейблы исходного ряда, либо `all`).

| Метрика | Смысл |
|---|---|
| `anomaly_score` | знаковое отклонение в «сигмах» |
| `anomaly_value` | текущее (сглаженное) значение |
| `anomaly_expected_low` | нижняя граница коридора нормы |
| `anomaly_expected_high` | верхняя граница коридора нормы |
| `anomaly_active` | 1, если аномалия подтверждена `for_points` раз подряд |

Кроме них на `/metrics` отдаются стандартные метрики `prometheus-client` (`python_*`, `process_*`).

## Файл событий

`events.jsonl` содержит по одной JSON-строке на событие. Строки пишутся только при смене состояния (`start` или `end`), а не на каждой проверке. Пример формата (значения условные):

```json
{"ts": 1796000000.0, "event": "start", "metric": "cpu_busy", "series": "all", "value": 0.92, "low": 0.0, "high": 0.18, "score": 41.3}
```

| Поле | Смысл |
|---|---|
| `ts` | unix-время события |
| `event` | `start` или `end` |
| `metric`, `series` | какая метрика и какой ряд |
| `value`, `low`, `high`, `score` | значение, границы коридора и score в момент события |

Состояние «активна ли аномалия» хранится в памяти, поэтому после перезапуска процесса оно сбрасывается, и по продолжающейся аномалии `start` может быть записан повторно.

## Конфигурация

Файл `detector/config.yaml`, путь можно сменить флагом `--config`.

| Ключ | Значение по умолчанию | Смысл |
|---|---|---|
| `prometheus_url` | `http://localhost:9090` | откуда брать историю |
| `exporter_port` | `8000` | порт, на котором детектор отдаёт свои метрики |
| `interval_seconds` | `15` | как часто пересчитывать |
| `step` | `15s` | шаг `query_range`, лучше равный `scrape_interval` Prometheus |
| `window_minutes` | `90` | сколько истории брать для baseline |
| `for_points` | `3` | сколько проверок подряд должна держаться аномалия |
| `events_file` | `/var/lib/detector/events.jsonl` | куда писать события (путь под systemd, см. ниже) |
| `metrics` | 7 метрик | список проверяемых метрик |

Каждая метрика в списке `metrics`:

```yaml
- name: cpu_busy                      # имя, попадёт в лейбл metric (уникальное)
  query: '1 - avg(rate(node_cpu_seconds_total{mode="idle"}[1m]))'   # любой PromQL
  detector: mad                       # mad | ewma
  params: {threshold: 5, direction: high, abs_floor: 0.02}
```

Параметры (`params`) и их значения по умолчанию:

| Параметр | По умолчанию | Смысл |
|---|---|---|
| `threshold` | `5.0` | ширина коридора в «сигмах» |
| `min_history` | `60` | минимум точек истории, пока детектор молчит |
| `smooth` | `3` | медиана скольких последних точек (нечётное число) |
| `direction` | `both` | `both`, `high` или `low`: в какую сторону считать отклонение аномалией |
| `abs_floor` | `1e-9` | минимальный масштаб, защита от нулевого MAD на плоских метриках |
| `rel_floor` | `0.02` | то же, но относительно значения центра |
| `alpha` | `0.05` | только для `ewma`: скорость забывания |

`abs_floor` стоит подбирать под единицы метрики. Для доли CPU это сотые доли (`0.02`), для байтов в секунду десятки тысяч (`20000`).

Метрики из конфига по умолчанию:

| Имя | Алгоритм | Направление |
|---|---|---|
| `cpu_busy` | mad | high |
| `mem_used_ratio` | mad | high |
| `load1` | ewma | high |
| `disk_io_busy` | mad | high |
| `net_rx_bytes` | mad | both |
| `context_switches` | ewma | high |
| `temp_max_celsius` | mad | high |

## Свой алгоритм

Новый алгоритм это подкласс `Detector` с методом `baseline(history)`, который возвращает `(центр, масштаб)`, и запись в словаре `DETECTORS`:

```python
# detector/detectors.py
class IQRDetector(Detector):
    """Центр: медиана. Масштаб: межквартильный размах, приведённый к σ."""

    def baseline(self, history):
        q1, med, q3 = np.percentile(history, [25, 50, 75])
        return float(med), float((q3 - q1) / 1.349)


DETECTORS["iqr"] = IQRDetector
```

После этого в конфиге можно писать `detector: iqr`. Тест `test_registry_has_both_algorithms` проверяет точный состав реестра, поэтому при добавлении алгоритма его нужно обновить. Тест `test_config_is_valid` сам убедится, что в конфиге нет неизвестных имён алгоритмов.

## Запуск как сервис (systemd)

Схема: код принадлежит root и доступен сервису только на чтение, состояние пишется в отдельный каталог. Так взломанный или упавший сервис не может переписать собственный код.

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin detector
sudo mkdir -p /opt/detector
sudo cp -r detector requirements.txt /opt/detector/
sudo python3 -m venv /opt/detector/venv
sudo /opt/detector/venv/bin/pip install -r /opt/detector/requirements.txt
```

`/etc/systemd/system/detector.service`:

```ini
[Unit]
Description=Anomaly detector (Prometheus exporter)
After=network-online.target docker.service
Wants=network-online.target

[Service]
User=detector
Group=detector
WorkingDirectory=/opt/detector
StateDirectory=detector
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/detector/venv/bin/python -m detector.main
Restart=on-failure
RestartSec=5
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now detector
systemctl status detector --no-pager
journalctl -u detector -f
```

`StateDirectory=detector` заставляет systemd создать `/var/lib/detector` с владельцем `detector`, именно туда пишется `events.jsonl` (путь по умолчанию в конфиге). Без него запись события упала бы с `PermissionError`: каталог с кодом сервису писать нельзя, и это правильно.

Если Prometheus запущен в Docker, а детектор на хосте, в `prometheus.yml` цель указывается как `host.docker.internal:8000`, а в `docker-compose.yml` для этого есть `extra_hosts` с `host-gateway` (уже настроено в этом репозитории).

## Демонстрация: искусственные аномалии

Скрипт `scripts/inject_anomaly.sh` нагружает машину через `stress-ng` и записывает окно нагрузки в `injections.log` (строка `начало конец тип`, unix-время).

```bash
sudo apt install stress-ng
./scripts/inject_anomaly.sh cpu 120      # cpu | mem | io, длительность в секундах
```

Ставь длительность от 90 секунд: аномалия подтверждается только после `for_points` проверок подряд, плюс работает сглаживание медианой, так что короткая нагрузка может не успеть сработать. В `events.jsonl` появятся `start` и `end`, а `injections.log` позволяет сопоставить срабатывания с реально вызванными аномалиями. Скрипта автоматической оценки precision/recall в репозитории пока нет, сопоставление делается вручную.

Скрипт рассчитан на GNU/Linux (`stress-ng`, GNU `date`).

## Разработка

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/ruff check .
.venv/bin/pytest -q
```

Тесты работают на синтетических данных (фиксированный `seed`), проверяют алгоритмы, направление отклонения, защиту от плоских рядов, запись событий и валидность `config.yaml`. На GitHub их запускает CI (`.github/workflows/ci.yml`, Python 3.13).

**Версии зависимостей закреплены** (`==`) и в `requirements.txt`, и в `requirements-dev.txt`. CI падает, если появится строка без точной версии. Обновление библиотеки делается отдельным коммитом: меняется одна строка, CI прогоняет тесты на новой версии.

## Пример CI/CD на собственную машину

В репозитории лежат `.gitlab-ci.yml` и `deploy/deploy.sh`: это конфигурация автора для GitLab с раннером на самой Raspberry Pi. Они нужны как пример, а не как универсальный инструмент: пути (`/opt/detector`) и правило `sudoers` заточены под одну схему. Идея деплоя такая:

1. Каждая версия кладётся в `releases/<хэш коммита>`.
2. Симлинк `current` переключается атомарно (`ln` во временное имя, затем `mv -T`).
3. Сервис перезапускается, затем до 90 секунд проверяется, что он жив и отдаёт собственную метрику `anomaly_score` (а не просто любой ответ на `/metrics`).
4. Если проверка не прошла, симлинк возвращается на предыдущий релиз, а job всё равно считается проваленной.

Раннеру разрешены только две команды через `sudoers` (правило создаётся через `visudo`):

```
gitlab-runner ALL=(root) NOPASSWD: /usr/bin/systemctl restart detector, /usr/bin/systemctl is-active detector
```

GitHub файл `.gitlab-ci.yml` игнорирует.

## Безопасность

- Экспортёр детектора слушает `0.0.0.0:8000` без аутентификации, а Prometheus в `docker-compose.yml` публикует `9090` на всех интерфейсах. Это нормально для домашней сети, но не выставляй эти порты в интернет. Закрывай их файрволом или привязывай к нужному интерфейсу.
- `node-exporter` в compose-файле запущен с `network_mode: host`, `pid: host` и смонтированной корневой файловой системой в режиме только для чтения. Это стандартная схема для сбора метрик хоста, но прочитай настройки перед использованием на чужих машинах.
- Образы `prom/prometheus` и `prom/node-exporter` взяты с тегом `latest`. Для долгой эксплуатации зафиксируй версии.

## Ограничения

- Сезонность (суточные и недельные циклы) не моделируется: алгоритмы смотрят только на окно в 90 минут. Для метрик с выраженным суточным ритмом возможны ложные срабатывания.
- Уведомлений нет. Детектор публикует `anomaly_active`, а оповещения настраиваются отдельно, например правилами Prometheus и Alertmanager.
- Состояние (серии подряд, «активна ли аномалия») хранится в памяти и теряется при перезапуске.
- Проект небольшой и развивается по ходу практики: формат конфига и метрик может меняться.

## Лицензия

[MIT](LICENSE)
