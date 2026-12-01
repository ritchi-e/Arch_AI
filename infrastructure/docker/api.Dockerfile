FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml README.md ./
COPY engine engine
COPY adapters adapters
RUN pip install --no-cache-dir ".[api,postgres,assistant,adapters]"
COPY apps/api apps/api
COPY data data
COPY challenges challenges
COPY --from=web /web/dist apps/web/dist
RUN useradd -m archsim && chown -R archsim /app
USER archsim
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--app-dir", "apps/api", "--host", "0.0.0.0", "--port", "8000"]
