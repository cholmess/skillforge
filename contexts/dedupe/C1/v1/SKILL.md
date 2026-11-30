# Customer deduplication: skill v1

## Mental model

You get about 1,000 customer records from several source systems of different quality. Some real customers appear 2–5 times, with noise: case, accents, typos, nicknames, "Last, First", phone formats, abbreviated addresses, missing fields. You return a partition of the records into customers, plus a short list of pairs you cannot decide.

What drives the score:

- **The baseline already merges exact lowercased emails.** That scores 0 after normalization, so you earn points only for what you add: duplicates whose emails differ or are missing, and avoiding the baseline's wrong merges (different people sharing one email).
- **B-cubed F1 is 80% and is per record.** One wrong merge of two 4-record groups damages precision for 8 records. One missed 2-record duplicate damages recall for 2. A big wrong merge costs much more than a few missed pairs, and chains of "A looks like B, B looks like C" are the usual way to produce one.
- **Flags F1 is 20% of the raw score, and after normalization it can be a large part of what you can win.** The baseline flags nothing. A small, precise flag list is worth real points; a huge list has near-zero precision and is worth nothing.
- **An invalid run scores 0.** Missing id, exception, malformed flag and timeout all count. Validity comes before cleverness.

My own results on the practice exports were only 0.21–0.43, with large rule systems. On one export my run_dev scores went 0.29 → 0.35 → 0.29 as I added rules. Extra rules do not reliably help, so measure every change and keep only the ones that pay.

The pipeline to build is: **normalize → block (candidate pairs) → judge each pair by evidence → cluster with a conflict guard → flag the undecided middle → emit a valid answer**.

## Key concepts

**1. Normalized comparison keys per field.** Never compare raw strings. Missing values are `""` but also things like `N/A`, `none`, `unknown`, `-`, `0000000`.

- *Name*: lowercase, strip accents, drop titles (mr, dr, herr…) and remember suffixes (jr/sr/ii) separately. Handle `Last, First` and token order swaps. The result is a tuple of tokens.
- *Email*: lowercase, strip spaces and `mailto:`, drop `+tag`. Keep local part and domain separately. The local part without dots and digits is useful for "typo in the email" checks.
- *Phone*: digits only, drop extensions and leading zeros. Compare by **trailing digits** so `+1 512…`, `1512…` and `(512)…` agree. Do not assume a US 10-digit length, because other exports may come from other countries.
- *Address*: lowercase, strip punctuation, expand or collapse abbreviations (st/street, ave/avenue, str/strasse). The number tokens (house number, postal code) discriminate. Street words confirm.
- *legacy_customer_id*: when non-empty and equal it is a strong link, but only after checking it is not a placeholder shared by many records.

**2. Evidence strength, and key frequency.** Strong identifiers are email, phone, legacy id and the full address. A value is strong only if it is rare. If one email, phone or legacy id is shared by many records with clearly different names, it is a placeholder or a shared contact: a company `contact@`/`info@` address, a switchboard number, a family landline. Such a value proves nothing by itself. Count how many records and how many distinct names each key has before trusting it.

**3. The name is a gate, not a key.** Classify the name relation of a pair into levels:

- *same*: equal token sets, or the same after nickname or typo allowance.
- *compatible*: an initial against a full name, a single token against a full name, a nickname.
- *partial*: same surname with a different given name. This is typical for family members and colleagues.
- *conflict*: nothing matches.

Then combine the level with the other fields:

- Strong identifier + name same or compatible → same person.
- Strong identifier + name conflict → different people sharing a contact detail.
- Name same + no identifier agreeing → not enough to merge. Common names collide.

**4. Blocking.** Do not compare all pairs with expensive fuzzy logic. Index records by keys (normalized email, phone tail, legacy id, address number tokens, name tokens) and only compare records that share a key. Cap the block size. A key shared by 100 records is a common surname or a placeholder, and it generates thousands of useless pairs. See `snippets/blocking.py`.

**5. Clustering with a guard.** Plain union-find over accepted pairs is transitive, so one bad pair glues two customers together. Process the strongest pairs first. Refuse a union when any member of one group conflicts with any member of the other (different given name, Jr vs Sr). See `snippets/guarded_union.py`. The refused pairs are natural flag candidates.

**6. Flags are the middle band.** A flag means the evidence points both ways, or is too thin. Typical candidates:

- A strong identifier agrees but the name is only *partial* or *compatible by an initial*.
- The name is the same and only weak context agrees (same city, postcode or company) with no identifier.
- Same name and same address, but a Jr/Sr suffix or contact details that all differ.
- A union refused by the guard.

These are not flags: pairs with two or more independent agreeing identifiers and a compatible name (clearly the same), and pairs with fully different names sharing a generic value (clearly different).

## Decision principles

1. **Validity first.** Build the result from `[r.id for r in records]` so every id gets a label. Give any record you did not cluster its own unique label. Emit flags as 2-tuples of two different existing ids, deduplicated. If a later stage such as flag generation fails, return the clusters with `flags=[]` rather than crash. Guard every `x[0]` and every split against empty strings.
2. **Determinism.** Record order is shuffled on every evaluation. Sort the records by id at the start. Sort pairs before unioning. Never let the result depend on set or dict iteration order of ambiguous ties.
3. **Merge on two independent agreements or one strong one plus the name gate.** Good merge rules, roughly in order of safety:
   - Same rare email/phone/legacy id and name same or compatible.
   - Same name and same address (number tokens equal, street words mostly equal).
   - Same name and email local parts within one typo on the same domain.
   - Same name and same email local part on domains that differ by a typo.
4. **One field alone never merges, except a rare exact strong identifier with a non-conflicting name.** Name alone, address alone (household) or company alone never merge.
5. **A conflict vetoes.** Different given names that are both real, distinct names (Maria/Mario, Daniel/Daniela, John/Joan) are a conflict even at edit distance 1. Apply typo tolerance only to tokens of 4–5 letters or more, and prefer it for surnames. A short list of known distinct names that must never be treated as typos of each other is worth having.
6. **Nicknames need a table** (bill/william, bob/robert, pepe/jose, hans/johannes…). A prefix rule (`dan`→`daniel`) is a weaker fallback: accept it only together with another agreeing field.
7. **Treat frequency as suspicion.** Before blocking, blank out any email/phone/legacy value carried by many records (6 or more, say) with many distinct names. For moderately shared values (2–5 records with different names), keep the value but require the name gate.
8. **Company records.** When `company` is filled and the email local part is generic (contact, info, sales, office…), different people at the same company share the email, phone and address. Require the person name to agree. Do not merge on the shared contact details.
9. **Flags: few and principled.** Decide the flag rule from the evidence pattern, not from a similarity score that is slightly under threshold. Start with the narrowest rule and widen it only if run_dev improves. For flagged pairs, the default is to leave them unmerged unless the evidence leans clearly toward the same person. Test both choices.
10. **Generalize.** Use no record ids, and no fixed country code, postcode shape or state list. Trailing-digit phone comparison, accent folding and token-based addresses work across formats.
11. **Spend run_dev on ablations.** Good sequence: (a) baseline plus normalization only, (b) plus the phone/legacy/address rules, (c) plus fuzzy names, (d) plus flags. Keep a change only if the score went up. Revert it otherwise.

## Common mistakes

- **Merging on empty or placeholder values.** Two records with `""` phone, or both `N/A`, end up in one block. *Detect*: one giant cluster, or a block key that is empty. *Avoid*: skip falsy keys in blocking, and normalize placeholders to `""` first.
- **Chaining.** A~B by phone, B~C by address, A and C are different people. *Detect*: clusters larger than about 6, or clusters containing two different given names. *Avoid*: use the guarded union. As a safety net, re-split any oversized or name-inconsistent cluster using only its strongest edges.
- **Trusting shared emails.** The baseline merges all records with the same email, and some of those are different people (company contact address, family account). Copying that behaviour caps you at its mistakes. *Avoid*: apply the name gate to same-email pairs too. Same email with conflicting names should not merge, and with a partial name it is a flag candidate.
- **Over-fuzzy names.** Edit distance ≤ 1 on 3–4 letter names, or prefix matching on surnames, merges different people. *Detect*: merged pairs whose given names are both common real names. *Avoid*: length thresholds, the distinct-names list, and no prefix rule for surnames.
- **Under-merging from over-strict rules.** I did this as well. Requiring exact name equality loses `TOM RIVERA`/`Thomas Rivera`, doubled letters (`CHRISTOPPHER`), swapped order, missing accents. *Detect*: the score barely beats the baseline after adding identifiers. *Avoid*: allow nickname, typo and initial levels when a strong identifier agrees.
- **Over-flagging.** Flagging every near-threshold pair, or every same-surname pair, destroys flag precision. *Detect*: a flag count comparable to the record count, or a score that does not move, or drops, when flags are added. *Avoid*: narrow evidence-pattern rules. Never flag pairs that your rules call clearly the same or clearly different.
- **Timeouts.** All-pairs comparison with `difflib` or an uncached edit distance. *Avoid*: blocking with caps, an early exit when token lengths differ too much, and caching token-pair comparisons in a dict (the same name tokens recur constantly).
- **Order dependence.** Greedy merging in input order gives different clusters after a shuffle, so scores jitter between runs of the same code. *Avoid*: sort by id and sort the pairs.
- **Crashes on odd input.** Empty name, a name that is only a title, an email without `@`, a phone with 3 digits, a single-token name. Every parser must return a harmless empty value for these.
- **Tuning by feel.** Stacking rule after rule without measuring made my score go up, then back down. Change one thing per run_dev.

## Self-check

Before submitting, verify with run_dev:

1. **`valid: True`** and no validator messages. The validator runs a 5-record synthetic export and checks id coverage, flag shape, an obvious duplicate, unrelated people, and order independence.
2. **Score above 0**, and higher than your previous version. If a change lowered the score, revert it.
3. **Flags ablation**: run once with `flags=[]` and once with your flags. Keep the flags only if they add to the score. If they do not, narrow the rule rather than widen it.
4. **Cluster sanity**, computed inside your code while developing:
   - The largest cluster is no more than a handful of records.
   - No cluster holds two conflicting given names.
   - The number of clusters is plausibly 50–85% of the number of records.
   - The flag count is a small fraction of the record count.
5. **Runtime** is far below 60 s. Aim for under 10 s, because other exports may be larger or have bigger blocks.
6. **No hard-coding**: no record ids, and no assumptions about US phone length or postcode format that would break on a foreign export.
7. **Same result when the record order is reversed.**
