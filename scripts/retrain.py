"""Prepare and verify reviewed snapshots for a later, separately approved NLP run."""
import argparse
import json
from pathlib import Path
import sys

from generator.reviewed_data import prepare, verify
from generator.retraining import train_candidate, evaluate_candidate
from generator.model_registry import activate, rollback


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    prep = sub.add_parser('prepare')
    prep.add_argument('--train', type=Path, required=True)
    prep.add_argument('--evaluation', type=Path, required=True)
    prep.add_argument('--output', type=Path, required=True)
    prep.add_argument('--seed', type=int, required=True)
    check = sub.add_parser('verify')
    check.add_argument('snapshot', type=Path)
    train = sub.add_parser('train')
    train.add_argument('--snapshot', type=Path, required=True)
    train.add_argument('--output', type=Path, required=True)
    train.add_argument('--iterations', type=int, required=True)
    evaluation = sub.add_parser('evaluate')
    evaluation.add_argument('--snapshot', type=Path, required=True)
    evaluation.add_argument('--candidate', type=Path, required=True)
    evaluation.add_argument('--active-classifier', type=Path, required=True)
    evaluation.add_argument('--active-ner', type=Path, required=True)
    activation = sub.add_parser('activate')
    activation.add_argument('--registry', type=Path, required=True)
    activation.add_argument('--snapshot', type=Path, required=True)
    activation.add_argument('--candidate', type=Path, required=True)
    activation.add_argument('--approve', action='store_true')
    activation.add_argument('--reason', required=True)
    undo = sub.add_parser('rollback')
    undo.add_argument('--registry', type=Path, required=True)
    undo.add_argument('--activation-id', required=True)
    undo.add_argument('--approve', action='store_true')
    undo.add_argument('--reason', required=True)
    args = parser.parse_args(argv)
    try:
        if args.operation == 'prepare':
            result = prepare(args.train, args.evaluation, args.output, args.seed)
        elif args.operation == 'verify':
            result = verify(args.snapshot)
        elif args.operation == 'train':
            result = train_candidate(args.snapshot, args.output, iterations=args.iterations)
        elif args.operation == 'activate':
            result = activate(args.registry, args.candidate, args.snapshot, approved=args.approve, reason=args.reason)
        elif args.operation == 'rollback':
            result = rollback(args.registry, args.activation_id, approved=args.approve, reason=args.reason)
        else:
            result = evaluate_candidate(args.snapshot, args.candidate, args.active_classifier, args.active_ner)
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
