"""The only TCP entrypoint exposes service health and the canonical Shuying location."""
from .engine import create

app = create()
