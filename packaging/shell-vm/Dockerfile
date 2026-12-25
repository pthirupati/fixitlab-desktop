# The Linux system inside shell.wasm, where shell-script labs run on computers without an OS sandbox.
# Pinned by digest; build.py records the exact package versions next to the result.
FROM --platform=linux/riscv64 alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
RUN apk add --no-cache bash coreutils gawk sed grep findutils tar gzip diffutils procps util-linux-misc setpriv curl jq bc \
    && adduser -D -u 1000 learner
ENV LANG=C.UTF-8
