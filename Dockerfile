FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
# Editable on purpose. The cache path is worked out from the package's own location
# (analysis.CACHE_PATH); a normal install would put the nightly job's cache under
# site-packages while app.py, which imports from ./src, used /app/.cache.
RUN pip install --no-cache-dir -e ".[app,pdf]"
COPY app.py ./
CMD ["streamlit", "run", "app.py", "--server.port=8512", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]
