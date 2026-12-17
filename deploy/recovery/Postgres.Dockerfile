# PostgreSQL 16 remains supported; keep the upstream base immutable.
FROM postgres:16.16-alpine@sha256:1d5b02d3a9941fbd52437db4107f8c52d6297dac553ca1e5c299ebb3756b4857 AS patched
# The official image bundles gosu built with vulnerable Go stdlib. Native Alpine
# su-exec implements the user/group switch used by docker-entrypoint.sh without
# that Go runtime. Preserve both executable names expected by the upstream image.
RUN apk add --no-cache su-exec=0.3-r0 libxml2=2.13.9-r5 "libcrypto3>=3.5.10-r0" "libssl3>=3.5.10-r0" "busybox>=1.37.0-r32" "busybox-binsh>=1.37.0-r32" "ssl_client>=1.37.0-r32" "krb5-libs>=1.22.4-r0" \
    && rm /usr/local/bin/gosu /usr/local/bin/su-exec \
    && ln -s /sbin/su-exec /usr/local/bin/gosu \
    && ln -s /sbin/su-exec /usr/local/bin/su-exec \
    && gosu postgres sh -c 'test "$(id -u)" = 70' \
    && su-exec 65534:65534 sh -c 'test "$(id -u)" = 65534'

# Copy each runtime rootfs directory explicitly into a clean runtime so deleted Go
# binaries stay absent from lower layers without a recursive root copy (S6470).
FROM scratch
COPY --from=patched /bin /bin
COPY --from=patched /docker-entrypoint-initdb.d /docker-entrypoint-initdb.d
COPY --from=patched /etc /etc
COPY --from=patched /lib /lib
COPY --from=patched /media /media
COPY --from=patched /run /run
COPY --from=patched /sbin /sbin
COPY --from=patched /usr /usr
COPY --from=patched /var /var
RUN mkdir -p /dev /home /mnt /opt /proc /root /srv /sys /tmp \
    && chmod 0700 /root /tmp \
    && chown 70:70 /tmp
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=en_US.utf8 PG_MAJOR=16 PG_VERSION=16.16 PGDATA=/var/lib/postgresql/data
VOLUME /var/lib/postgresql/data
EXPOSE 5432
USER 70:70
STOPSIGNAL SIGINT
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD ["pg_isready", "-q", "-h", "127.0.0.1", "-t", "2"]
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["postgres"]
