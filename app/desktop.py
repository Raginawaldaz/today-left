"""启动本机服务，并打开桌面窗口。"""

from __future__ import annotations

import logging
import socket
import threading
import time
import urllib.error
import urllib.request

import uvicorn
import webview

from app.main import app
from app.paths import log_path


def _setup_logging() -> None:
    logging.basicConfig(
        filename=str(log_path()),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_until_ready(port: int, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("本地服务启动超时")


def start_server(port: int) -> uvicorn.Server:
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="today-left-server", daemon=True)
    thread.start()
    wait_until_ready(port)
    return server


def run_desktop(port: int = 0) -> None:
    _setup_logging()
    chosen = port or find_free_port()
    server = start_server(chosen)
    logging.info("desktop window opening on port %s", chosen)
    try:
        webview.create_window("today-left", f"http://127.0.0.1:{chosen}/", width=1180, height=780)
        webview.start()
    finally:
        server.should_exit = True
        logging.info("desktop window closed")
