#!/usr/bin/env python3
"""Reject native skip instructions from commit/PR metadata; never execute PR content.

This is defense in depth. A push/PR workflow cannot override native GitHub skips.
Owner-approved server-side rules are still required for prevention before dispatch.
"""
import re
import sys

SKIP=re.compile(r"\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]|skip-checks\s*:\s*true",re.I)

def check(message):
    if SKIP.search(message):
        raise ValueError('Native CI skip directive denied; mandatory checks must execute')

if __name__=='__main__':
    try: check(sys.stdin.read())
    except ValueError as error: raise SystemExit(str(error))
