FROM golang:1.26.12-alpine@sha256:d34389256c71ba781b9caf896befc399bc5327885fe91de8d3edf449a6c04b2c AS terraform

ARG TERRAFORM_VERSION=1.17.2
ARG TERRAFORM_COMMIT=ae094fc0ee6d4f3d2a990b40ac48a6d2dbaeb53e
ARG TERRAFORM_SRC_SHA256=2d18c7197f1bae9e92c1b0ade01700d0c505de8e43ba9be11e4be050d629832e

WORKDIR /tf-src
RUN apk add --no-cache ca-certificates curl tar
COPY terraform-patch/go.mod terraform-patch/go.sum /tf-patch/
RUN set -eu \
    && curl --fail --silent --show-error --location --proto '=https' --max-time 120 \
       "https://github.com/hashicorp/terraform/archive/${TERRAFORM_COMMIT}.tar.gz" -o /tmp/terraform-src.tar.gz \
    && printf '%s  %s\n' "${TERRAFORM_SRC_SHA256}" /tmp/terraform-src.tar.gz | sha256sum -c \
    && tar --no-same-owner --strip-components=1 -xzf /tmp/terraform-src.tar.gz -C /tf-src \
    && rm -f /tmp/terraform-src.tar.gz \
    && test "$(cat version/VERSION)" = "${TERRAFORM_VERSION}" \
    && cp /tf-patch/go.mod /tf-patch/go.sum /tf-src/ \
    && GOTOOLCHAIN=local GOSUMDB=sum.golang.org go mod download \
    && if GOTOOLCHAIN=local go list -deps . | grep -Eq '^golang\.org/x/crypto/openpgp(/|$)'; then exit 1; fi \
    && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 GOTOOLCHAIN=local \
       go build -mod=readonly -trimpath -buildvcs=false -ldflags="-w -s" -o /bin/terraform .

FROM golang:1.26.12-alpine@sha256:d34389256c71ba781b9caf896befc399bc5327885fe91de8d3edf449a6c04b2c AS builder

WORKDIR /app

RUN apk add --no-cache ca-certificates

COPY --from=service_identity . /service-identity
COPY go.mod go.sum ./
RUN go mod download

COPY . .

RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
    go build -trimpath -ldflags="-s -w" \
    -o /infrastructure-service ./cmd/server


RUN cd /service-identity && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /cloudforge-health ./cmd/cloudforge-health

FROM alpine:3.22

RUN apk add --no-cache ca-certificates wget 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' 'busybox>=1.37.0-r21' 'busybox-binsh>=1.37.0-r21' 'ssl_client>=1.37.0-r21' 'zlib>=1.4-r0' \
    && addgroup -g 1000 -S appgroup \
    && adduser -u 1000 -S appuser -G appgroup \
    && mkdir -p /var/lib/cloudforge/terraform \
    && chown -R appuser:appgroup /var/lib/cloudforge

COPY --from=terraform /bin/terraform /usr/local/bin/terraform
COPY --from=terraform /tf-src/LICENSE /usr/share/doc/terraform/LICENSE

COPY --from=builder /cloudforge-health /usr/local/bin/cloudforge-health
COPY --from=builder /infrastructure-service /usr/local/bin/infrastructure-service

RUN terraform version

USER appuser

EXPOSE 8081

ENTRYPOINT ["/usr/local/bin/infrastructure-service"]
