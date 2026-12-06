import argparse
import os
import platform
from pathlib import Path

import uvicorn

from backend.app import create_app
from backend.models.config import read_config


def main():
    parser = argparse.ArgumentParser(description="Run the littleGateway loopback server.")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--database", type=Path, default=Path("littlegateway.sqlite3"))
    parser.add_argument("--frontend", type=Path, default=Path("frontend/dist"))
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Port must be between 1024 and 65535.")
    if not args.dev and (os.geteuid() == 0 or platform.system() != "Linux"):
        parser.error("Production requires Linux and an unprivileged service account.")
    app = create_app(read_config(args.config), args.database, args.frontend, port=args.port, dev=args.dev)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
        server_header=False,
        access_log=False,
        ws_max_size=4096,
        ws_max_queue=4,
        limit_concurrency=64,
        timeout_keep_alive=5,
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    main()
