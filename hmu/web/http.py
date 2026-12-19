"""What a route handler gets (Request) and gives back (Reply); the server turns them into HTTP."""

import json
import ntpath
import urllib.parse
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    body: bytes
    headers: Mapping[str, str]
    # Locks a handler takes for the rest of the request (the queue review lock); closed after the reply is sent.
    operations: ExitStack = field(default_factory=ExitStack)
    # review.json of the open job, read once by the server for routes that need it.
    review: dict | None = None

    def json(self) -> Any:
        return json.loads(self.body) if self.body else {}

    def q(self, name: str, default: str = '') -> str:
        return self.query.get(name, [default])[0]

    def original_name(self) -> str:
        return ntpath.basename(urllib.parse.unquote(self.headers.get('X-Original-Filename', '')))


@dataclass
class Reply:
    status: int
    data: Any
    ctype: str = 'application/json'
