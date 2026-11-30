#!/usr/bin/env python3
"""Offline review-contract validation ONLY. Does not authorize any side effects.

A future trusted deployment controller must authenticate receipts and atomically
consume/revoke IDs. Until that integration is independently approved, execution
is deliberately unavailable, including for otherwise valid contracts.
"""
import re


def validate_contract(receipt, expected, *, now, independent_reviewers, used_ids, revoked_ids):
    fields = {'id', 'purpose', 'source', 'artifact_sha256', 'scope_sha256',
              'run_id', 'run_attempt', 'requester', 'approver', 'issued_at', 'expires_at'}
    if set(receipt) != fields or set(expected) != {'purpose', 'source', 'artifact_sha256', 'scope_sha256', 'run_id', 'run_attempt', 'requester'}:
        raise ValueError('Exact approval contract required')
    if receipt['purpose'] not in {'restricted-acceptance', 'production', 'solo-portfolio-demo'}:
        raise ValueError('No publication or synthetic approval conversion')
    if any(receipt[key] != value for key, value in expected.items()):
        raise ValueError('Approval identity or scope mismatch')
    if (not isinstance(receipt['id'], str) or not re.fullmatch(r'[a-zA-Z0-9-]{16,128}', receipt['id'])
            or receipt['id'] in used_ids or receipt['id'] in revoked_ids):
        raise ValueError('Replayed or revoked approval')
    if receipt['purpose'] == 'solo-portfolio-demo':
        if type(receipt['approver']) is not int or receipt['approver'] not in independent_reviewers:
            raise ValueError('Enrolled reviewer required')
    else:
        if (type(receipt['approver']) is not int or receipt['approver'] not in independent_reviewers
                or receipt['approver'] == receipt['requester']):
            raise ValueError('Independent approval required')
    for key, size in [('source',40), ('artifact_sha256',64), ('scope_sha256',64)]:
        if not isinstance(receipt[key],str) or not re.fullmatch('[0-9a-f]{'+str(size)+'}',receipt[key]):
            raise ValueError('Exact immutable identities required')
    max_duration = 345600 if receipt['purpose'] == 'solo-portfolio-demo' else 3600
    if (any(type(receipt[key]) is not int for key in ['issued_at','expires_at','run_id','run_attempt','requester'])
            or min(receipt['run_id'],receipt['run_attempt'],receipt['requester']) <= 0
            or not receipt['issued_at'] <= now < receipt['expires_at']
            or receipt['expires_at'] - receipt['issued_at'] > max_duration):
        raise ValueError('Fresh bounded approval required')


def authorize_execution(*args, **kwargs):
    raise ValueError('Deployment and restricted acceptance execution disabled pending trusted approval integration')


class DurableApprovalController:
    """Signature-authenticated review ledger; never a production executor.

    Operator-controlled reviewer keys/policy and SQLite directory are trust anchors.
    No identity, reviewer set, clock or gate status is accepted from the receipt.
    A consumed approval is an at-most-once reservation, not permission to retry effects.

    Snapshot Rollback Limitation (Portfolio Mode):
    In portfolio mode, local SQLite WAL ledger guarantees ACID transactions and
    concurrent write fencing on the host filesystem. However, unlike an external
    witness in an independent cloud account, a local ledger shares the host node/disk
    lifecycle. Restoring a host disk snapshot or VM checkpoint can revert consumed
    approval state. The controller fails closed on SQLite integrity or storage errors.
    """
    def __init__(self, database, reviewer_keys, policy, clock=None):
        import sqlite3
        import time
        from pathlib import Path
        import runpy
        self.sqlite3 = sqlite3
        self.database = str(database)
        self.keys = dict(reviewer_keys)
        self.policy = dict(policy)
        self.clock = clock or time.time
        self.verify = runpy.run_path(str(Path(__file__).with_name('durable-release.py')))['verify_signature']
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, receipt BLOB NOT NULL, state TEXT NOT NULL CHECK(state IN (\'ready\',\'consumed\',\'revoked\')), consumed_at INTEGER)')

    def connect(self):
        try:
            db = self.sqlite3.connect(self.database, timeout=30)
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=FULL')
            status = db.execute('PRAGMA quick_check').fetchone()
            if not status or status[0] != 'ok':
                raise ValueError('Ledger storage integrity failure: database corrupt; fail-closed')
            return db
        except self.sqlite3.DatabaseError as err:
            raise ValueError('Ledger storage integrity failure: database corrupt; fail-closed') from err

    def authenticated(self, receipt, signature, expected):
        import json
        reviewer = receipt.get('approver')
        if type(reviewer) is not int or reviewer not in self.keys:
            raise ValueError('Unknown authenticated reviewer')
        data = json.dumps(receipt, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
        self.verify(data, signature, self.keys[reviewer])
        context = {'repository', 'workflow'}
        if (not context <= set(receipt) or not context <= set(expected)
                or any(receipt[k] != expected[k] or expected[k] != self.policy[k] for k in context)):
            raise ValueError('Pinned repository/workflow required')
        validate_contract({k:v for k,v in receipt.items() if k not in context},
                          {k:v for k,v in expected.items() if k not in context}, now=int(self.clock()),
                          independent_reviewers=set(self.keys), used_ids=set(), revoked_ids=set())
        # Exact protected scope/purpose is pinned by controller configuration, not requester input.
        if (expected['scope_sha256'], expected['purpose']) not in self.policy['protected_scopes']:
            raise ValueError('Unprotected scope')
        return data

    def register(self, receipt, signature, expected):
        data = self.authenticated(receipt, signature, expected)
        try:
            with self.connect() as db:
                db.execute('INSERT INTO approvals VALUES (?, ?, ?, NULL)', (receipt['id'], data, 'ready'))
        except self.sqlite3.IntegrityError as error:
            raise ValueError('Approval ID already registered or revoked') from error

    def revoke(self, identity):
        # Only the authenticated control-plane operator may call this method.
        with self.connect() as db:
            db.execute("INSERT INTO approvals VALUES (?, ?, 'revoked', NULL) ON CONFLICT(id) DO UPDATE SET state='revoked'", (identity, b''))

    def consume(self, receipt, signature, expected):
        data = self.authenticated(receipt, signature, expected)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # Recheck freshness after waiting for a concurrent writer's lock.
            self.authenticated(receipt, signature, expected)
            changed = db.execute("UPDATE approvals SET state='consumed', consumed_at=? WHERE id=? AND receipt=? AND state='ready'",
                                 (int(self.clock()), receipt['id'], data)).rowcount
            if changed != 1:
                raise ValueError('Unknown, consumed or revoked approval')
        # Crash after commit permanently spends the ID. Recovery must inspect execution
        # receipts and obtain a NEW approval; never reset it to ready.
        return receipt['id']
