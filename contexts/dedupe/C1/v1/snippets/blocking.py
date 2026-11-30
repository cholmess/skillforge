from collections import defaultdict

def candidate_pairs(keys_per_record, cap=60):
    """keys_per_record[i] = iterable of hashable block keys of record i.
    Returns {(i, j), i < j} sharing a key. Empty keys and oversized blocks are skipped."""
    blocks = defaultdict(list)
    for i, keys in enumerate(keys_per_record):
        for k in set(keys):
            if k:
                blocks[k].append(i)
    pairs = set()
    for members in blocks.values():
        if 2 <= len(members) <= cap:
            for x in range(len(members)):
                for y in range(x + 1, len(members)):
                    pairs.add((members[x], members[y]))
    return pairs
