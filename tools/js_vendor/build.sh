#!/bin/sh
# Rebuild backend/apps/labs/jsrealm/*.bundle.js from the pinned packages (needs Node and network). The bundles are
# committed so that building and testing the app needs neither.
set -eu
cd "$(dirname "$0")"
npm install --no-audit --no-fund
out=../../backend/apps/labs/jsrealm
# The development build of React: act() only exists there.
for name in react sucrase; do
  npx esbuild "$name-entry.js" --bundle --minify --format=iife --target=es2020 --legal-comments=eof \
    --define:process.env.NODE_ENV='"development"' \
    --banner:js="/* Built by tools/js_vendor. React and react-test-renderer: MIT, (c) Meta Platforms, Inc. Sucrase: MIT, (c) Alec Larson and contributors. */" \
    --outfile="$out/$name.bundle.js"
done
