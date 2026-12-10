#!/bin/bash
# Double-click to start the Tilawat app, then it opens in your browser.
cd "$(dirname "$0")"
python3 app/serve.py 8777 &
sleep 1
open "http://127.0.0.1:8777/app/index.html"
wait
