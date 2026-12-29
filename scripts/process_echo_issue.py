#!/usr/bin/env python3
"""Legacy public issue ingestion is held pending authenticated review design.

This local candidate intentionally does not read issue bodies or write records.
Use safety-integrity synthetic tests to inspect the proposed review model.
Original implementation is preserved in repository history.
"""
import sys

def main() -> int:
    print("SAFETY HOLD: legacy issue ingestion is disabled. No request accessed or recorded.", file=sys.stderr)
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
