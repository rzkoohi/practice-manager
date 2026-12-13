"""Launch the practice manager in a browser.

Double-click this file (or run: python run.py).
Starts a localhost-only server and opens your default browser.
"""
import os
import sys
import threading
import webbrowser

import uvicorn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from backend.main import create_app  # noqa: E402

DB_PATH = os.path.join(HERE, 'data', 'practice.db')

if __name__ == '__main__':
    app = create_app(DB_PATH)
    url = 'http://127.0.0.1:8765'
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print('Practice Manager running at ' + url)
    print('Data file: ' + DB_PATH)
    print('Press Ctrl+C to stop.')
    uvicorn.run(app, host='127.0.0.1', port=8765, log_level='warning')
