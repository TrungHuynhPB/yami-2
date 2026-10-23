import asyncio

from app.workers.runner import worker_loop


def main() -> None:
    asyncio.run(worker_loop())


if __name__ == "__main__":
    main()
