#!/bin/sh
# Runs in an Alpine container (sources.py). For each "origin version commit" line of /in/origins: the package recipe
# with its patches from that aports commit, and the upstream files it names, verified against the recipe's checksums.
set -eu
apk add --no-cache abuild git >/dev/null
echo 'DISTFILES_MIRROR=https://distfiles.alpinelinux.org/distfiles/v3.22' >> /etc/abuild.conf
git init -q /aports
cd /aports
git remote add origin https://gitlab.alpinelinux.org/alpine/aports.git
git config remote.origin.promisor true
git config remote.origin.partialclonefilter blob:none
while read -r origin version commit; do
    echo "source of $origin $version"
    cd /aports
    git fetch -q --depth 1 --filter=blob:none origin "$commit" </dev/null
    repo=main
    [ -n "$(git ls-tree "$commit" "main/$origin")" ] || repo=community
    git checkout -q "$commit" -- "$repo/$origin" </dev/null
    out="/out/$origin-$version"
    mkdir -p "$out/distfiles"
    cp -R "$repo/$origin" "$out/aport"
    cd "$out/aport"
    built=$(set +eu; . ./APKBUILD >/dev/null 2>&1 </dev/null; echo "$pkgver-r$pkgrel")
    [ "$built" = "$version" ] || { echo "$origin: the recipe is $built, the image has $version" >&2; exit 1; }
    CARCH=riscv64 SRCDEST="$out/distfiles" abuild -F fetch verify </dev/null
    rm -rf src
done < /in/origins
chown -R "$1" /out
