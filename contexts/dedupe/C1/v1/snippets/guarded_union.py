def make_clusters(n, scored_pairs, conflict):
    """scored_pairs: (score, i, j) for pairs judged 'same person'; conflict(i, j) is True
    when two records cannot be one person. Refuses merges that would join conflicting members."""
    parent = list(range(n))
    members = {i: [i] for i in range(n)}
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    refused = []
    for s, i, j in sorted(scored_pairs, key=lambda t: (-t[0], t[1], t[2])):
        a, b = find(i), find(j)
        if a != b and any(conflict(p, q) for p in members[a] for q in members[b]):
            refused.append((i, j))
        elif a != b:
            parent[b] = a
            members[a].extend(members.pop(b))
    return [find(i) for i in range(n)], refused
