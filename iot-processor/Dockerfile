FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --timeout 90 -r requirements.txt
COPY src/ ./src/
COPY model/skab.joblib ./model/skab.joblib
CMD ["python", "-u", "src/main.py"]
