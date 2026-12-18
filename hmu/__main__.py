"""Command line: python -m hmu prepare|export|prepare-case|export-case|recover."""

import argparse
import json

from hmu.detect.pipeline import prepare, prepare_case, recover_job
from hmu.pdf.export import export, export_case

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    prep = sub.add_parser('prepare')
    prep.add_argument('pdf')
    prep.add_argument('--job', required=True)
    prep.add_argument('--study-id', default='HMU_CASE_0001')
    exp = sub.add_parser('export')
    exp.add_argument('--job', required=True)
    exp.add_argument('--draft', action='store_true')
    exp.add_argument('--approve-all', action='store_true')
    pcase = sub.add_parser('prepare-case')
    pcase.add_argument('path')
    pcase.add_argument('--job', required=True)
    pcase.add_argument('--study-id', default='HMU_CASE_0001')
    ecase = sub.add_parser('export-case')
    ecase.add_argument('--job', required=True)
    ecase.add_argument('--draft', action='store_true')
    recover = sub.add_parser('recover')
    recover.add_argument('--job', required=True)
    recover.add_argument('--source', required=True)
    recover.add_argument('--new-job', required=True)
    args = parser.parse_args()
    if args.command == 'recover':
        d = recover_job(args.job, args.source, args.new_job)
        print(json.dumps({'job': str(args.new_job), 'job_id': d['job_id'], 'status': d['status']}))
    elif args.command == 'prepare':
        d = prepare(args.pdf, args.job, study_id=args.study_id)
        print(
            json.dumps(
                {
                    'pages': len(d['pages']),
                    'job': args.job,
                    'ocr_pages': d['ocr_pages_count'],
                    'watermarks_removed': len(d['watermarks_removed']),
                }
            )
        )
    elif args.command == 'export':
        out, result = export(args.job, args.draft, approve_all=args.approve_all)
        print(json.dumps({'output': str(out), 'status': result['status']}))
    elif args.command == 'prepare-case':
        m = prepare_case(args.path, args.job, study_id=args.study_id)
        print(json.dumps({'files': len(m['files']), 'job': args.job}))
    elif args.command == 'export-case':
        res = export_case(args.job, draft=args.draft, approve_all=False)
        print(json.dumps(res))
