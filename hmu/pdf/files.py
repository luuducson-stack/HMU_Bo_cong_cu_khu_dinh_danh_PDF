"""Folder listings that find the same files, in the same order, on every OS."""


def by_extension(paths, extension):
    """The paths whose name ends with `extension` in any letter case, as `glob('*.pdf')` does on Windows.

    On Linux `glob('*.pdf')` skips 'X.PDF', which the intake accepts; patient IDs written in it were then never collected.
    """
    return [p for p in paths if p.name.lower().endswith(extension)]


def windows_order(path):
    """Sort key giving the order Windows gives Path objects (by lower-cased parts) on every OS; a tie falls back to the exact name."""
    return tuple(part.lower() for part in path.parts), path.parts
