# QuantForge for Render: build the web app, then the Python service.
FROM node:22-slim AS web
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY web/ui web/ui
RUN npm run ui:build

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
COPY deploy/start.sh deploy/start.sh
COPY --from=web /build/web/ui/dist web/ui/dist
RUN chmod +x deploy/start.sh
EXPOSE 10000
CMD ["deploy/start.sh"]
