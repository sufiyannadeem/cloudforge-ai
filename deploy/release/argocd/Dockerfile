# The release driver checks this base's cached image ID before building.
ARG BASE_IMAGE=cloudforge-alpine:locked
FROM ${BASE_IMAGE} AS build
ENV PATH=/usr/local/go/bin:$PATH GOTOOLCHAIN=local GOPROXY=off GOSUMDB=sum.golang.org GOENV=off GOWORK=off \
    CGO_ENABLED=0 GOOS=linux GOARCH=amd64 GOFLAGS="-mod=vendor -trimpath -buildvcs=true" \
    GODEBUG=tarinsecurepath=0,zipinsecurepath=0
COPY inputs/go1.27.4.linux-amd64.tar.gz /locked/
COPY inputs/argocd.tar inputs/helm.tar inputs/kustomize.tar inputs/git-lfs.tar /locked/
COPY source-commits.txt /locked/source-commits.txt
COPY build.sh /lock-build.sh
COPY inputs/connect-proxy.tar /locked/
RUN --mount=type=bind,source=inputs/build-apks,target=/locked-apks \
    apk --no-network --no-cache --repositories-file /dev/null add /locked-apks/*.apk \
    && /bin/sh /lock-build.sh \
    && mkdir /src/connect-proxy \
    && tar --no-same-owner -xf /locked/connect-proxy.tar -C /src/connect-proxy \
    && cc -O2 -fPIE -pie -fstack-protector-strong -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3 \
       -DSOCKLEN_T=socklen_t '-D__sighandler_t=void(*)(int)' \
       -Wl,-z,relro,-z,now -o /out/connect-proxy /src/connect-proxy/connect.c

FROM ${BASE_IMAGE} AS runtime
RUN --mount=type=bind,source=inputs/apks,target=/locked-apks apk --no-network --no-cache --repositories-file /dev/null add /locked-apks/*.apk \
    && rm -f /etc/apk/repositories /var/log/apk.log \
    && addgroup -S argocd \
    && adduser -S -D -u 999 -G argocd -h /home/argocd argocd \
    && mkdir -p /app/config/ssh /app/config/tls /app/config/gpg/source /app/config/gpg/keys \
    && chown 999:999 /app/config/gpg/keys \
    && chmod 0700 /app/config/gpg/keys \
    && touch /app/config/ssh/ssh_known_hosts \
    && ln -s /app/config/ssh/ssh_known_hosts /etc/ssh/ssh_known_hosts
COPY --from=build /out/ /usr/local/bin/
COPY inputs/NOTICE.txt /usr/share/doc/cloudforge-argocd/NOTICE.txt
# All three scripts come from the authenticated Argo CD source tree.
RUN ln -s entrypoint.sh /usr/local/bin/uid_entrypoint.sh \
    && ln -s /usr/local/bin/connect-proxy /usr/bin/connect-proxy \
    && git lfs install --skip-repo --system \
    && git config --system --remove-section filter.lfs \
    && git config --system filter.lfs.clean "git-lfs clean -- %f" \
    && git config --system filter.lfs.smudge "git-lfs smudge -- %f" \
    && git config --system filter.lfs.process "git-lfs filter-process" \
    && git config --system filter.lfs.required true \
    && command -v git ssh gpg gpg-agent connect-proxy bash \
    && for cmd in server repo-server cmp-server application-controller notifications applicationset-controller k8s-auth commit-server; do \
         ln -s argocd "/usr/local/bin/argocd-$cmd" || exit 1; \
       done
ENV ARGOCD_USER_ID=999 USER=argocd HOME=/home/argocd GRPC_ENABLE_TXT_SERVICE_CONFIG=false
USER 999:999
WORKDIR /home/argocd
ENTRYPOINT ["/sbin/tini", "--"]
CMD ["/usr/local/bin/argocd"]
