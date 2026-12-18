FROM pgvector/pgvector:0.8.7-pg18@sha256:c29f30688a9ad961691bdf0ec1650717cc132a5814619d80f80463d6e4c42e47
# pgaudit, plus pinned Debian 12 security fixes (HIGH/CRITICAL in the base image).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-18-pgaudit=18.1-1.pgdg12+1 \
        apt=2.6.2 \
        libapt-pkg6.0=2.6.2 \
        libpam-modules=1.5.2-6+deb12u3 \
        libpam-modules-bin=1.5.2-6+deb12u3 \
        libpam-runtime=1.5.2-6+deb12u3 \
        libpam0g=1.5.2-6+deb12u3 \
        libzstd1=1.5.4+dfsg2-5+deb12u1 \
        zstd=1.5.4+dfsg2-5+deb12u1 \
        zlib1g=1:1.2.13.dfsg-1+deb12u1 \
        bsdutils=1:2.38.1-5+deb12u4 \
        libblkid1=2.38.1-5+deb12u4 \
        libc-bin=2.36-9+deb12u15 \
        libc-l10n=2.36-9+deb12u15 \
        libc6=2.36-9+deb12u15 \
        libmount1=2.38.1-5+deb12u4 \
        libsmartcols1=2.38.1-5+deb12u4 \
        libuuid1=2.38.1-5+deb12u4 \
        locales=2.36-9+deb12u15 \
        login=1:4.13.1+dfsg1-0+deb12u1 \
        mount=2.38.1-5+deb12u4 \
        passwd=1:4.13.1+dfsg1-0+deb12u1 \
        util-linux=2.38.1-5+deb12u4 \
        util-linux-extra=2.38.1-5+deb12u4 \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /usr/local/bin/gosu
# Replaces the Go gosu binary (deleted above, so scanners see it is gone and
# not merely overwritten) with a setpriv shim (see the file).
COPY --chmod=0755 infra/postgres/gosu /usr/local/bin/gosu
# Hands the role passwords to the init scripts on first start (see the script).
COPY --chmod=0755 infra/postgres/tr-entrypoint.sh /usr/local/bin/tr-entrypoint.sh
ENTRYPOINT ["tr-entrypoint.sh"]
