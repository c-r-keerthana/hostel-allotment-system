import asyncio
from typing import Any, Callable, Optional, TypeVar

T = TypeVar("T")


async def run_db(fn: Callable[[], T]) -> T:
    """Execute a synchronous Supabase/PostgREST call in a worker thread."""
    return await asyncio.to_thread(fn)


def first_data(resp: Any) -> Optional[Any]:
    """Safely extract `.data` from single/maybe_single Supabase responses."""
    if resp is None:
        return None
    data = getattr(resp, "data", None)
    return data if data else None


def list_data(resp: Any) -> list:
    """Safely extract list `.data` from Supabase query responses."""
    if resp is None:
        return []
    data = getattr(resp, "data", None)
    return data if isinstance(data, list) else []
