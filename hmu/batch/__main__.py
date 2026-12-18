"""Command line: python -m hmu.batch enqueue|run|status|pause|resume."""

import json
from pathlib import Path

from hmu.batch.store import discover_sources, enqueue, list_jobs, pause_queue, resume_queue
from hmu.batch.coordinator import run_if_idle, start_background


def main():
    import argparse

    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('enqueue', 'run', 'status', 'pause', 'resume'):
        command = commands.add_parser(name)
        command.add_argument('--queue', required=True)
        if name == 'enqueue':
            command.add_argument('--input-dir', required=True)
        if name == 'run':
            command.add_argument('--jobs', type=int, default=2)
            command.add_argument('--ocr-workers', type=int, default=1)
            command.add_argument('--render-workers', type=int, default=1)
    args = parser.parse_args()
    path = Path(args.queue)
    if args.command == 'enqueue':
        result = {'ids': enqueue(path, discover_sources(args.input_dir))}
    elif args.command == 'run':
        result = run_if_idle(path, jobs=args.jobs, ocr_workers=args.ocr_workers, render_workers=args.render_workers)
    elif args.command == 'pause':
        pause_queue(path)
        result = {'paused': True}
    elif args.command == 'resume':
        resume_queue(path)
        result = {'pid': start_background(path)}
    else:
        result = {
            'jobs': [
                {k: r[k] for k in ('id', 'pages', 'state', 'revision', 'duplicate_of')}
                for r in list_jobs(path, details=False)
            ]
        }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
