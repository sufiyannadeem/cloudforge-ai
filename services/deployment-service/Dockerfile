# Build stage
FROM golang:1.26.12-alpine@sha256:d34389256c71ba781b9caf896befc399bc5327885fe91de8d3edf449a6c04b2c AS builder

WORKDIR /app

RUN apk add --no-cache ca-certificates

COPY --from=service_identity . /service-identity
COPY go.mod go.sum ./

RUN go mod download

COPY . .

RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
    go build -trimpath -ldflags="-s -w" \
    -o /deployment-service ./cmd/server

RUN cd /service-identity && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /cloudforge-health ./cmd/cloudforge-health

# Runtime stage
FROM alpine:3.22

RUN apk add --no-cache ca-certificates wget 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' 'busybox>=1.37.0-r21' 'busybox-binsh>=1.37.0-r21' 'ssl_client>=1.37.0-r21' 'zlib>=1.4-r0' kubectl aws-cli \
    && addgroup -g 1000 -S appgroup \
    && adduser -u 1000 -S appuser -G appgroup \
    && mkdir -p /var/lib/cloudforge/kube /home/appuser/.kube /home/appuser/.aws \
    && chown -R appuser:appgroup /var/lib/cloudforge /home/appuser

COPY --from=builder /cloudforge-health /usr/local/bin/cloudforge-health
COPY --from=builder /deployment-service /usr/local/bin/deployment-service

USER appuser

EXPOSE 8082

ENTRYPOINT ["/usr/local/bin/deployment-service"]
