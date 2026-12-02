FROM python:3.12-slim
WORKDIR /app
COPY app.py clinical_utils.py ./
COPY web ./web
ENV PYTHONUNBUFFERED=1 CASE_AGENT_DB_PATH=/data/case_index.sqlite PORT=8765
EXPOSE 8765
CMD ["python", "app.py", "--host", "0.0.0.0"]
