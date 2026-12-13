# QuantForge for Render: the Python service, serving the web pages as plain files (no build step).
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 TZ=Asia/Kolkata
WORKDIR /app
COPY pyproject.toml README.md alembic.ini ./
COPY src src
RUN pip install -e .
COPY config config
COPY migrations migrations
COPY backtest_contracts backtest_contracts
COPY backtest_experiments backtest_experiments
COPY backtest_rankings backtest_rankings
COPY docs/reviews docs/reviews
COPY web/charts web/charts
COPY web/signin web/signin
COPY web/welcome web/welcome
COPY web/home web/home
COPY web/app web/app
COPY deploy/start.sh deploy/start.sh
RUN chmod +x deploy/start.sh
EXPOSE 10000
CMD ["deploy/start.sh"]
