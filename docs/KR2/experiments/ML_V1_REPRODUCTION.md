# Воспроизведение ML v1.0 · M0.3

28.11.2026 на Windows x64 запущен штатный модуль FastAPI из `ml_model/` с сохранёнными артефактами проекта. Использованы Python **3.11.9**, XGBoost **3.2.0** (официальная CPU-сборка), scikit-learn **1.8.0**, pandas **3.0.1** и NumPy **2.3.5**. Версии XGBoost и scikit-learn извлечены из метаданных сохранённой модели и энкодера. Версии Python, pandas и остальных пакетов зафиксированы для проверенного воспроизведения. Исторические версии этих пакетов при обучении артефакта неизвестны. [Манифест зависимостей](requirements-v1-win-py311.txt), [официальная CPU-сборка](https://pypi.org/project/xgboost-cpu/3.2.0/).

- `GET /health` вернул `model_loaded: true`.
- `GET /teams` вернул 46 известных модели команд.
- `POST /predict` для Arsenal — Chelsea вернул 29,04% на победу Arsenal, 58,54% на ничью и 12,42% на победу Chelsea. Сумма вероятностей равна 1 с допуском округления.
- SHA-256 пяти исходных файлов, включая `epl_final.csv` и `xgboost_model.pkl`, совпали до и после запуска. `pip check` прошёл.

Это проверка инференса текущего артефакта. Качество и прирост будут измеряться по M0.4–M0.5 и M3 на общем отложенном тесте. [Результат HTTP-проверки с SHA-256](ml-v1-smoke.json).

Проверки Go также прошли. `gofmt -l` пуст, `go build ./...` и `go vet ./...` завершились успешно. Unit-тесты и интеграционные тесты на отдельном локальном PostgreSQL 17 прошли, покрытие `internal/` составляет **75,6%**.

## Как повторить на Windows x64

На этом компьютере окружение и проверенные wheel-файлы находятся в `.tmp/kr2-ml-v1/`. Для повторного запуска из корня проекта достаточно выполнить команду.

```powershell
& .\.tmp\kr2-ml-v1\venv\Scripts\python.exe -X utf8 -B docs/KR2/experiments/verify_ml_v1.py
```

Для создания окружения с нуля нужен Python 3.11 x64 и пакеты из манифеста. Скрипт запускает сервис на свободном порту loopback, проверяет HTTP и завершает сервер. [Python 3.11.9 для Windows в NuGet](https://www.nuget.org/packages/python/3.11.9).

```powershell
py -3.11 -m venv .tmp/kr2-ml-v1/venv
$python = '.\.tmp\kr2-ml-v1\venv\Scripts\python.exe'
& $python -m pip install --only-binary=:all: -r docs/KR2/experiments/requirements-v1-win-py311.txt
& $python -m pip check
& $python -X utf8 -B docs/KR2/experiments/verify_ml_v1.py
```
