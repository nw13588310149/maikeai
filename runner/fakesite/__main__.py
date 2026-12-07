"""python -m fakesite --port 8190"""

from __future__ import annotations

import argparse

import uvicorn


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="fakesite", description="假平台站")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8190)
    args = parser.parse_args(argv)
    uvicorn.run("fakesite.app:app", host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
