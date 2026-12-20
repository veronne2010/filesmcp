FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir -e .
ENV HOST=0.0.0.0 PORT=8000 FILESMCP_DATA=/data
EXPOSE 8000
VOLUME ["/data"]
CMD ["python", "-m", "files_mcp.server"]
