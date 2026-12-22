# Supplemental runtime requires a separate immutable acquisition/signature contract.
# No image is built or published in this batch. Build context is repository root.
FROM python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/cloudforge
RUN apk add --no-cache "krb5-libs>=1.22.4-r0" "libcrypto3>=3.5.10-r0" "libssl3>=3.5.10-r0" "busybox>=1.37.0-r35" "busybox-binsh>=1.37.0-r35" "ssl_client>=1.37.0-r35" "sqlite-libs>=3.54.1-r0" "zlib>=1.4-r0" \
    && python -m pip uninstall -y pip
COPY services/security-runtime /opt/cloudforge/services/security-runtime
COPY scripts/durable-release.py scripts/release-authorization.py scripts/release-images.py scripts/review_workspace.py scripts/review-scanner-dispositions.py /opt/cloudforge/scripts/
USER 10001:10001
EXPOSE 8443
# Approval mode additionally requires acquired/pinned openssl and cosign binaries.
ENTRYPOINT ["python", "/opt/cloudforge/services/security-runtime/connect_proxy.py"]
