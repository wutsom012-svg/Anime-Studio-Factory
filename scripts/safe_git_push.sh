#!/usr/bin/env bash
set -e
git pull --rebase origin main || true
git push origin main
