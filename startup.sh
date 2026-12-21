#!/usr/bin/env bash
# Single worker so the in-process scheduler cannot run twice on one instance.
gunicorn -w 1 -k uvicorn.workers.UvicornWorker api:app --bind 0.0.0.0:8000 --timeout 120 --access-logfile - --error-logfile -
