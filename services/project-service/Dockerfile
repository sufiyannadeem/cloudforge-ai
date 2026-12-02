# ---------- Build stage ----------
FROM golang:1.26.11-alpine@sha256:ecb67f987aa1a57794c91d19ade7ae0209f2f0f5496aaef9e6ae85ddf92d02ab AS builder

WORKDIR /app

RUN apk add --no-cache git ca-certificates

COPY --from=service_identity . /service-identity
COPY go.mod go.sum ./

RUN go mod download

COPY . .

RUN gofmt -w .

RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
    go build -trimpath -ldflags="-s -w" \
    -o /project-service ./cmd/server


RUN cd /service-identity && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /cloudforge-health ./cmd/cloudforge-health

# ---------- Runtime stage ----------
FROM alpine:3.22

WORKDIR /app

RUN apk add --no-cache ca-certificates wget 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' 'busybox>=1.37.0-r21' 'busybox-binsh>=1.37.0-r21' 'ssl_client>=1.37.0-r21' \
    && addgroup -S appgroup \
    && adduser -S appuser -G appgroup

COPY --from=builder /cloudforge-health /usr/local/bin/cloudforge-health
COPY --from=builder /project-service /app/project-service

RUN chown -R appuser:appgroup /app

USER appuser

EXPOSE 8080

ENV APP_ENV=production
ENV SERVER_PORT=8080

ENTRYPOINT ["/app/project-service"]
