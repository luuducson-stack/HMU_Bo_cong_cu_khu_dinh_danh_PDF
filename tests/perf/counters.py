"""Call counter for performance tests: wraps the real function, never replaces it.

A module that did `from x import f` holds its own binding, so patch the name where it is looked up at runtime.
"""

import functools
import importlib
from collections import Counter
from contextlib import contextmanager
from unittest.mock import patch


def _resolve(target):
    """'pkg.mod.Class.attr' -> (owner object, 'attr'); the longest importable prefix is the module."""
    parts = target.split('.')
    for i in range(len(parts) - 1, 0, -1):
        try:
            owner = importlib.import_module('.'.join(parts[:i]))
        except ImportError:
            continue
        for name in parts[i:-1]:
            owner = getattr(owner, name)
        return owner, parts[-1]
    raise ImportError(f'cannot resolve {target!r}')


@contextmanager
def count_calls(target, by_page=False):
    """Count calls to `target` (dotted path). by_page=True counts a fitz.Page method by `self.number`, else under 'total'."""
    owner, name = _resolve(target)
    original = getattr(owner, name)
    counts = Counter()

    @functools.wraps(original)
    def wrapper(*args, **kwargs):
        counts[args[0].number if by_page else 'total'] += 1
        return original(*args, **kwargs)

    with patch.object(owner, name, wrapper):
        yield counts
