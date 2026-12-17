FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ ./src/
COPY prompt/ ./prompt/
CMD ["python", "-u", "src/main.py"]
