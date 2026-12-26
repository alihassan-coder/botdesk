#!/usr/bin/env bash
# TEMPORARY: sums up what tests/support/probe.py wrote.
cd "$1" || exit 0
echo "@@ clean teardowns: $(cat clean-*.log 2>/dev/null | wc -l)"
echo "@@ with tasks left: $(cat left-*.log 2>/dev/null | grep -c '^LEFT')"
echo "@@ hung: $(cat hung-*.log 2>/dev/null | grep -c '^HUNG')"
echo "@@ leaked: $(cat leaked-*.log 2>/dev/null | grep -c '^LEAKED')"
cat summary-*.log 2>/dev/null | sed 's/^/@@ /'
echo "@@ where left tasks were waiting (innermost frames), counted:"
cat left-*.log 2>/dev/null | grep -B1 'waits for' | grep -v 'waits for\|^--' | sort | uniq -c | sort -rn | head -25 | sed 's/^/@@ /'
echo "@@ first hung:"
cat hung-*.log 2>/dev/null | head -150 | sed 's/^/@@ /'
echo "@@ first left:"
cat left-*.log 2>/dev/null | head -60 | sed 's/^/@@ /'
echo "@@ first leaked:"
cat leaked-*.log 2>/dev/null | head -30 | sed 's/^/@@ /'
