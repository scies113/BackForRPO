# ==========================================
# ML Prediction Service (ML v3) — Dockerfile
# ==========================================
FROM python:3.11-slim

WORKDIR /app

# OpenMP runtime (требуется для XGBoost)
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

# Копируем зависимости и устанавливаем
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем исходный код и артефакты ML v3 (а также legacy для совместимости)
COPY app.py v3_runtime.py model.py dataset.py train.py ./
COPY v3_model_b.pkl v3_model_c.pkl v3_state_store.pkl ./

EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
