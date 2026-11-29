# ML v2 / v3 — Пайплайн прогнозирования матчей АПЛ (`OpenPlay + FPL + Open-Meteo`)

## Описание изменений в ветке `ml_v2`

В этой ветке реализованы:
1. **Новая ML-модель (v2 / v3)** на базе датасета **OpenPlay (`data-v0.1.0`, 12 сезонов АПЛ 2014/15–2025/26)** с обогащением из **vaastav/Fantasy-Premier-League (10 сезонов 2016/17–2025/26)**, **Open-Meteo ERA5 (историческая погода)** и живым коннектором к **FPL API / fm-devlab/11footy-dataset**.
2. **Подключение ML v3 к Go-бэкенду и Docker-сервису `ml_model/`** (`V3-B` для раннего прогноза и `V3-C` для предматчевого прогноза с составами и травмами).
3. **Переработка роли `analyst` (Аналитик)** — полноценный конструктор настройки матча по признакам датасета (хозяин/гость, стартовый XI, схема, Elo/xG-Elo, травмы, дисквалификации, отдых, погода, FPL), пересчёт прогнозов и сценарная симуляция «что если».
4. **Обновлённая карта ролей (RBAC v3)** в корневом [`README.md`](../README.md).

## Сравнение качества моделей (строго без data leakage)

| Модель | Test-Overlap 24/25 (n=350)<br>Acc / LogLoss | Test-Full 24–26 (n=760)<br>Acc / LogLoss | Walk-Forward 21–26 (n=1 896)<br>Acc / LogLoss / Brier |
|---|---:|---:|---:|
| `Legacy V1 (epl_final.csv)` | 44,29% / 1,0797 | 43,29% / 1,0961 *(V1-OP)* | 48,58% / 1,0456 / 0,6252 |
| `V2-B (OpenPlay, 208 фич)` | 53,43% / 0,9992 | 50,13% / 1,0256 | 54,17% / 0,9796 / 0,5822 |
| **`V3-B Curated (FPL+Inj, 230 фич)`** | **54,00%** / **0,9939** | **51,05%** / 1,0306 | **54,32%** / **0,9767** / **0,5807** |
| `V2-C (OpenPlay + XI, 269 фич)` | 55,43% / 0,9923 | 51,05% / 1,0244 | 55,22% / 0,9749 / 0,5788 |
| **`V2-C + Injuries (Pre+Squad, 310 фич)`** | 54,00% / 0,9919 | 50,13% / 1,0250 | **55,22%** / **0,9734** / **0,5779** |
| **`V3-C Curated (FPL+Inj+XI, 312 фич)`** | 55,14% / **0,9859** | **51,45%** / 1,0295 | 54,59% / 0,9755 / 0,5796 |

## Структура `ml_model_v2/`

- `audit_openplay.py` — аудит целостности OpenPlay (SHA-256, составы, кросс-сверка с `epl_final.csv`).
- `features.py` / `train_and_compare.py` — генерация point-in-time признаков и обучение ML v2.
- `fetch_fpl.py` — стриминговая загрузка 10 сезонов `vaastav/Fantasy-Premier-League` (без утечки `xP`, 100% джоин).
- `fetch_weather.py` — загрузка почасовой погоды Open-Meteo ERA5 для всех 48 стадионов АПЛ.
- `live_feed.py` — живой коннектор к официальному FPL API (травмы/статусы), Open-Meteo Forecast и релизу `fm-devlab/11footy-dataset`.
- `features_v3.py` / `train_and_compare_v3.py` — расширенные признаки (погода, травмы/дисквалификации, FPL) и полная абляция.
- `ML_V2_REPORT.md` и `ML_V3_REPORT.md` — подробные отчёты по аудиту, абляции и статистической значимости.
- `artifacts/` — обученные модели и JSON-отчёты метрик (`metrics_comparison.json`, `metrics_v3_ablation.json`).

## Экспорт в продакшн-сервис (`ml_model/`)

```bash
python ml_model/export_v3_artifacts.py
```

Генерирует самодостаточные `ml_model/v3_model_b.pkl`, `ml_model/v3_model_c.pkl` и `ml_model/v3_state_store.pkl`, используемые в `ml_model/app.py` и `ml_model/Dockerfile`.
