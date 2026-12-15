#!/usr/bin/env bash
cd "$(dirname "$0")"
echo "DataChat - installing requirements..."
python3 -m pip install -r requirements.txt
echo
python3 app.py
