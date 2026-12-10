#!/usr/bin/env python3
"""Launch the SlopForge editor in your browser.

    python slopforge_editor.py            # http://127.0.0.1:8765
    python slopforge_editor.py --port 9000 --no-browser
"""
import argparse
import threading
import webbrowser

import uvicorn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}"
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"SlopForge editor: {url}  (Ctrl+C to stop)")
    uvicorn.run("ui.editor.server:app", host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
