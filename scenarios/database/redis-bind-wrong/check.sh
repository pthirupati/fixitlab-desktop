#!/bin/bash
# Passes only when Redis answers: the bind address is valid and the server is running.
redis-cli ping 2>/dev/null | grep -q PONG || exit 1
echo "OK: Redis responding"
