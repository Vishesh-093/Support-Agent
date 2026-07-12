from __future__ import annotations

import argparse

import uvicorn

from .server import ServerSettings, create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Support-Agent central control server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    uvicorn.run(create_app(ServerSettings.from_environment()), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
