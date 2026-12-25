# The Linux system inside shell.wasm, where shell-script labs run on computers without an OS sandbox.
# The base is pinned by digest and every added package by version (packages.lock), so that the source archive built
# beside it (sources.py) is the source of exactly these binaries. Alpine keeps only the newest revision of a package:
# when this step reports that a version cannot be found, update packages.lock.
FROM --platform=linux/riscv64 alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
COPY packages.lock /etc/fixitlab-packages.lock
RUN apk add --no-cache $(cat /etc/fixitlab-packages.lock) \
    && adduser -D -u 1000 learner
ENV LANG=C.UTF-8
