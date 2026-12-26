#!/bin/sh
# Runs in an Alpine container (sources.py). For each "origin version commit" line of /in/origins: the package recipe
# with its patches from that aports commit, and the upstream files it names, verified against the recipe's checksums.
# The recipes come from Alpine's GitHub mirror of aports (gitlab.alpinelinux.org refuses git from CI runners): the
# commit hashes are the same, and git checks what it receives against them.
set -eu

# Run a command that uses the network up to five times; if the last attempt fails too, so does the build.
retry() {
    attempt=1
    until "$@"; do
        [ "$attempt" -lt 5 ] || { echo "giving up after $attempt attempts: $*" >&2; return 1; }
        sleep $((attempt * 15))
        attempt=$((attempt + 1))
    done
}

retry apk add --no-cache abuild git >/dev/null
echo 'DISTFILES_MIRROR=https://distfiles.alpinelinux.org/distfiles/v3.22' >> /etc/abuild.conf
git init -q /aports
cd /aports
git remote add origin https://github.com/alpinelinux/aports.git
git config remote.origin.promisor true
git config remote.origin.partialclonefilter blob:none
while read -r origin version commit; do
    echo "source of $origin $version"
    cd /aports
    retry git fetch -q --depth 1 --filter=blob:none origin "$commit" </dev/null
    repo=main
    [ -n "$(git ls-tree "$commit" "main/$origin")" ] || repo=community
    rm -rf "$repo/$origin"  # an image can hold two versions of one origin: no files of the other one
    retry git checkout -q "$commit" -- "$repo/$origin" </dev/null  # downloads the files themselves
    out="/out/$origin-$version"
    mkdir -p "$out/distfiles"
    cp -R "$repo/$origin" "$out/aport"
    cd "$out/aport"
    built=$(set +eu; . ./APKBUILD >/dev/null 2>&1 </dev/null; echo "$pkgver-r$pkgrel")
    [ "$built" = "$version" ] || { echo "$origin: the recipe is $built, the image has $version" >&2; exit 1; }
    retry env CARCH=riscv64 SRCDEST="$out/distfiles" abuild -F fetch verify </dev/null
    rm -rf src
done < /in/origins
chown -R "$1" /out
