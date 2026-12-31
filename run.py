#!/usr/bin/env python3
"""Точка входа: uvicorn rubezh.main:app."""
import os
import sys

if __name__ == "__main__":
    import uvicorn
    host = os.environ.get("RUBEZH_HOST", "0.0.0.0")
    port = int(os.environ.get("RUBEZH_PORT", "8000"))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    uvicorn.run("main:app", host=host, port=port, log_level="info",
                ws_ping_interval=20, ws_ping_timeout=20)
