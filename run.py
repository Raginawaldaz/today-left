"""程序入口。默认打开桌面窗口；--no-window 只启动本机服务。"""

from __future__ import annotations

import argparse
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description="today-left 每日工作清单")
    parser.add_argument("--no-window", action="store_true", help="只启动本机服务，不打开窗口")
    parser.add_argument("--port", type=int, default=0, help="端口，0 表示自动选择空闲端口")
    parser.add_argument("--debug", action="store_true", help="输出详细日志，默认关闭")
    args = parser.parse_args()

    from app.core.logging_setup import setup_logging

    setup_logging(debug=args.debug)

    from app.core.single_instance import acquire_instance_lock, notify_running_instance

    # 桌面模式和 --no-window 都会读写同一个保险库，所以都要先抢锁
    instance_lock = acquire_instance_lock()
    if instance_lock is None:
        notify_running_instance()
        return

    try:
        _run(args)
    finally:
        instance_lock.release()


def _run(args: argparse.Namespace) -> None:
    if args.no_window:
        import uvicorn

        from app.core.desktop import find_free_port

        port = args.port or find_free_port()
        uvicorn.run(
            "app.core.main:app",
            host="127.0.0.1",
            port=port,
            log_level="debug" if args.debug else "warning",
        )
        return

    from app.core.desktop import run_desktop

    run_desktop(port=args.port, debug=args.debug)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
