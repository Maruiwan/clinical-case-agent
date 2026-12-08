FROM python:3.12-slim
WORKDIR /app
COPY app.py clinical_utils.py guideline_search.py patient_store.py ./
COPY web ./web
ENV PYTHONUNBUFFERED=1 CASE_AGENT_DB_PATH=/data/case_index.sqlite CASE_AGENT_PATIENT_DB_PATH=/data/patients.sqlite PORT=8765
EXPOSE 8765
CMD ["python", "app.py", "--host", "0.0.0.0"]
