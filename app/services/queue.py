import uuid

WAKE_QUEUE = "yami:wakeup"


async def enqueue(redis, session_id: uuid.UUID, *, times: int = 1) -> None:
    for _ in range(max(times, 1)):
        await redis.lpush(WAKE_QUEUE, str(session_id))
