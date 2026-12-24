# irt-router: dịch vụ HTTP chọn model LLM (CPU, ~1 GB RAM).
#
#   docker build -t irt-router .
#   docker run -d --name irt-router -p 8090:8090 --memory 2g --restart unless-stopped \
#       -e IRT_ROUTER_ADMIN_TOKEN=doi-token-nay -e IRT_ROUTER_AUTH_PUBLIC_KEYS=kid:khoa irt-router
#
# Chạy thử trên máy không cần khóa: thay IRT_ROUTER_AUTH_PUBLIC_KEYS bằng -e APP_ENV=development.
#
# Encoder multilingual-e5-small (~470 MB) được tải VÀO ẢNH lúc build → chạy không cần mạng.
ARG PYTHON_VERSION=3.11
FROM python:${PYTHON_VERSION}-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf HF_HUB_DISABLE_PROGRESS_BARS=1 HF_HUB_DISABLE_TELEMETRY=1 \
    APP_ENV=production IRT_ROUTER_ROOT=/app IRT_ROUTER_HOST=0.0.0.0 IRT_ROUTER_PORT=8090 IRT_ROUTER_NUM_THREADS=1

RUN groupadd --system --gid 10001 router && useradd --system --uid 10001 --gid router --home-dir /app --shell /usr/sbin/nologin router \
 && mkdir -p /app /opt/hf && chown router:router /app /opt/hf
WORKDIR /app

# torch bản CPU từ index riêng của PyTorch (không kéo CUDA vài GB)
COPY requirements.txt .
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt

COPY --chown=router:router pyproject.toml README.md ./
COPY --chown=router:router src/ src/
COPY --chown=router:router configs/ configs/
COPY --chown=router:router artifacts/predictor/ artifacts/predictor/
COPY --chown=router:router artifacts/registry/ artifacts/registry/
COPY --chown=router:router artifacts/cost_latency/ artifacts/cost_latency/
RUN pip install --no-deps -e . && mkdir -p /app/logs /app/.cache && chown -R router:router /app/logs /app/.cache

USER router
# Tải encoder vào ảnh (chỉ các file cần)
RUN python -c "from irt_router.embedding.encoder import load_hf_encoder; load_hf_encoder('intfloat/multilingual-e5-small', revision='614241f622f53c4eeff9890bdc4f31cfecc418b3')"
ENV HF_HUB_OFFLINE=1

EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=4).status==200 else 1)"
CMD ["irt-router", "serve"]
