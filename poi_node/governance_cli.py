"""Operator CLI for governed long-term memory. Local files only; no network access.

Exit codes: 0 success, 1 refused or failed integrity check, 2 usage error.
"""
from __future__ import annotations
import argparse
import base64
import json
import sqlite3
import sys
import time
import uuid
from contextlib import contextmanager, suppress
from pathlib import Path
from .backup import create_backup, create_backup_key, restore_backup, verify_backup
from .dual_memory import DualMemory
from .governed_promotion import PromotionService, attestation_message, request_digest
from .runtime_v2 import GovernanceRuntime
from .trust import (ROLES, ArtifactVault, EvaluatorRegistry, canonical, checkpoint_matches_ledger,
                    create_signing_key, load_private_key, sign_checkpoint)


@contextmanager
def open_state(root, quorum):
    """Open the governed stores; working.db and forged.db are shared with LearningCycle."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    registry = EvaluatorRegistry(root/'identities.db')
    try:
        runtime = GovernanceRuntime(root/'runtime.db', registry)
        try:
            with DualMemory(root/'working.db', root/'forged.db') as memory:
                yield PromotionService(memory, runtime, ArtifactVault(root/'private-artifacts'), quorum)
        finally:
            runtime.close()
    finally:
        registry.close()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, document):
    with Path(path).open('x', encoding='utf-8') as out:  # never overwrite a signed document
        json.dump(document, out, indent=2, sort_keys=True, ensure_ascii=False)
    return {'saved': str(path)}


def sign(key_path, message):
    return base64.b64encode(load_private_key(key_path).sign(message)).decode('ascii')


# Signing commands need only the request and a key, so signers can work on other machines.
def cmd_keygen(args):
    return {'public_key': create_signing_key(args.key), 'private_key_path': args.key}


def cmd_attest(args):
    message = attestation_message(read_json(args.request), args.id)
    return write_json(args.out, {'evaluator_id': args.id, 'decision': 'supported', 'signature': sign(args.key, message)})


def cmd_approve(args):
    if args.ttl <= 0:
        raise ValueError('ttl must be positive')
    digest = request_digest(read_json(args.request))
    payload = {'format': 'poi-approval-v1', 'approval_id': str(uuid.uuid4()), 'subject_hash': digest,
               'owner_id': args.id, 'expires_at': int(time.time()) + args.ttl}
    return write_json(args.out, {'payload': payload, 'signature': sign(args.key, canonical(payload))})


# Backup commands do not open the state directory for normal use, which could create or migrate it.
def cmd_backup_keygen(args):
    return {'backup_key_path': args.key, 'key_id': create_backup_key(args.key)}


def cmd_backup(args):
    return create_backup(args.state, args.key, args.to)


def cmd_backup_verify(args):
    return verify_backup(args.file, args.key)


def cmd_restore(args):
    return restore_backup(args.file, args.key, args.to)


def cmd_enroll(args, service):
    service.runtime.registry.enroll(args.id, args.label, args.public_key, args.role)
    return {'enrolled': args.id, 'role': args.role}


def cmd_set_role(args, service):
    service.runtime.registry.set_role(args.id, args.role)
    return {'id': args.id, 'role': args.role}


def cmd_revoke(args, service):
    service.runtime.registry.revoke(args.id, args.reason)
    return {'revoked': args.id}


def cmd_identities(args, service):
    return service.runtime.registry.identities()


def cmd_observe(args, service):
    return {'working_id': service.memory.remember_short(args.namespace, args.session, args.subject, args.content, args.ttl)}


def cmd_preserve(args, service):
    return service.vault.preserve(args.file)


def save_request(args, request):
    return {**write_json(args.out, request), 'digest': request_digest(request), 'request': request}


def cmd_request(args, service):
    return save_request(args, service.request_promotion(args.working_id, args.evidence))


def cmd_request_correction(args, service):
    return save_request(args, service.request_correction(args.working_id, args.evidence, args.reason))


def cmd_request_invalidation(args, service):
    return save_request(args, service.request_invalidation(args.namespace, args.subject, args.evidence, args.reason))


def cmd_history(args, service):
    return service.ledger.history(args.namespace, args.subject)


def cmd_search(args, service):
    keep = ('id', 'namespace', 'subject', 'claim', 'reviewer', 'score')
    return [{key: row[key] for key in keep} for row in service.ledger.search(args.question, args.namespace, args.limit)]


def cmd_apply(args, service):
    request, approval = read_json(args.request), read_json(args.approval)
    payload = approval['payload']
    registered = service.runtime.db.execute('SELECT 1 FROM approvals WHERE id=?', (payload['approval_id'],)).fetchone()
    if registered is None:
        with suppress(sqlite3.IntegrityError):  # another process registered it first
            service.runtime.register_approval(payload, approval['signature'])
    return service.apply(request, [read_json(path) for path in args.attestation], payload['approval_id'])


def cmd_recover(args, service):
    return service.recover()


def cmd_audit(args, service):
    return service.audit()


def cmd_checkpoint(args, service):
    identity = service.runtime.registry.active(args.id)
    if identity is None:
        raise PermissionError('active identity not enrolled')
    document = sign_checkpoint(service.memory.permanent, load_private_key(args.key), args.node, args.id, identity.label)
    if not service.runtime.registry.verify(document):
        raise PermissionError('key does not belong to this identity')
    return {**write_json(args.out, document), 'entries': document['payload']['entries']}


def cmd_check(args, service):
    document = read_json(args.file)
    signature = service.runtime.registry.verify(document)
    history = checkpoint_matches_ledger(document, service.memory.permanent)
    return {'ok': signature and history, 'signature_valid': signature, 'history_intact': history}


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m poi_node.governance_cli', description='Governed long-term memory')
    parser.add_argument('--state', default='private-poi-state', help='state directory (keep outside Git)')
    parser.add_argument('--quorum', type=int, default=2, help='minimum independent evaluators (>=2)')
    commands = parser.add_subparsers(dest='command', required=True)

    def add(name, handler, summary, *required, stateless=False):
        command = commands.add_parser(name, help=summary)
        for option in required:
            command.add_argument('--' + option, required=True)
        command.set_defaults(handler=handler, stateless=stateless)
        return command

    add('keygen', cmd_keygen, 'create a private signing key', 'key', stateless=True)
    add('enroll', cmd_enroll, 'pin an identity public key', 'id', 'label', 'public-key').add_argument('--role', choices=ROLES, default='evaluator')
    add('set-role', cmd_set_role, 'change an active identity role', 'id').add_argument('--role', choices=ROLES, required=True)
    add('revoke', cmd_revoke, 'permanently disable an identity', 'id', 'reason')
    add('identities', cmd_identities, 'list enrolled identities')
    add('observe', cmd_observe, 'store a working memory', 'namespace', 'session', 'subject', 'content').add_argument('--ttl', type=int, default=86400)
    add('preserve', cmd_preserve, 'copy an evidence file into the vault', 'file')
    add('history', cmd_history, 'show every ledger event for a subject', 'namespace', 'subject')
    find = add('search', cmd_search, 'find active claims by words', 'question')
    find.add_argument('--namespace')
    find.add_argument('--limit', type=int, default=10)
    promotion = add('request', cmd_request, 'ask to store a working memory long-term', 'out')
    correction = add('request-correction', cmd_request_correction, 'ask to replace a long-term claim', 'out', 'reason')
    invalidation = add('request-invalidation', cmd_request_invalidation, 'ask to retire a long-term claim', 'out', 'reason', 'namespace', 'subject')
    for command in (promotion, correction):
        command.add_argument('--working-id', type=int, required=True)
    for command in (promotion, correction, invalidation):
        command.add_argument('--evidence', action='append', required=True, help='vault SHA-256; repeatable')
    add('attest', cmd_attest, 'sign a request as an evaluator', 'request', 'id', 'key', 'out', stateless=True)
    add('approve', cmd_approve, 'sign a request as the owner', 'request', 'id', 'key', 'out', stateless=True).add_argument('--ttl', type=int, default=3600)
    add('apply', cmd_apply, 'verify signatures and apply a request', 'request', 'approval').add_argument('--attestation', action='append', required=True, help='repeatable')
    add('recover', cmd_recover, 'finish interrupted requests')
    add('audit', cmd_audit, 'check ledger, applied requests and evidence')
    add('checkpoint', cmd_checkpoint, 'sign the current ledger head', 'id', 'key', 'node', 'out')
    add('check', cmd_check, 'check a checkpoint against the ledger', 'file')
    add('backup-keygen', cmd_backup_keygen, 'create a backup encryption key', 'key', stateless=True)
    add('backup', cmd_backup, 'write an encrypted backup into a directory', 'key', 'to', stateless=True)
    add('backup-verify', cmd_backup_verify, 'test that a backup restores', 'file', 'key', stateless=True)
    add('restore', cmd_restore, 'restore a backup into a new directory', 'file', 'key', 'to', stateless=True)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.stateless:
            result = args.handler(args)
        else:
            with open_state(args.state, args.quorum) as service:
                result = args.handler(args, service)
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as error:  # PermissionError is an OSError
        print(json.dumps({'error': str(error), 'type': type(error).__name__}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))  # ASCII: Windows consoles may not be UTF-8
    results = result if isinstance(result, list) else [result]
    return int(any(item.get('ok') is False or item.get('state') == 'rejected' for item in results))


if __name__ == '__main__':
    raise SystemExit(main())
