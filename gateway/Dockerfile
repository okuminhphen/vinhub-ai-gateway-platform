# Gateway Go cho /v1 (specs/013-go-gateway).
#
#   docker build -t vinhub-gateway gateway
#   docker run --rm -p 127.0.0.1:8100:8100 --env-file gateway.env -v gateway-traces:/traces vinhub-gateway
#
# /traces giữ trace khi Redis lỗi. Không gắn volume thì xóa container là mất các trace chưa gửi được.
# Các biến cần có nằm ở mục Gateway Go trong .env.example.
FROM golang:1.27.5-bookworm AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY cmd/ cmd/
COPY internal/ internal/
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/gateway ./cmd/gateway && mkdir /out/traces

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/gateway /gateway
COPY --from=build --chown=65532:65532 /out/traces /traces
ENV APP_ENV=production GATEWAY_ADDRESS=:8100 GATEWAY_TRACE_DIR=/traces
USER 65532:65532
EXPOSE 8100
# Image không có shell, nên chính Gateway tự hỏi /health.
HEALTHCHECK --interval=10s --timeout=5s --start-period=5s --retries=3 CMD ["/gateway", "health"]
ENTRYPOINT ["/gateway"]
