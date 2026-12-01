"use client";

export interface DdRow {
  id: string;
  name: string;
  email: string;
  phone: string;
  address: string;
  created_at: string;
  true_customer: string; // "A", "B": which real customer the record belongs to
}

export interface DdSample {
  instance_id: string;
  policy: string;
  customers: { decision: "Correct merge" | "Wrong merge" | "Flagged"; n_true_customers: number; rows: DdRow[] }[];
}

const STYLE: Record<string, { cls: string; text: (n: number) => string }> = {
  "Correct merge": { cls: "badge-good", text: () => "The policy put these records in one group, and they are one customer." },
  "Wrong merge": { cls: "badge-bad", text: (n) => `The policy put these records in one group, but they are ${n} different customers.` },
  Flagged: { cls: "badge-warn", text: () => "The policy did not merge these records. It flagged the pair as too uncertain to decide." },
};

/** What the policy decided for a few customers: the records it grouped, and whether that was right. */
export function DedupeReplay({ sample }: { sample: DdSample }) {
  return (
    <>
      {sample.customers.map((c, i) => (
        <div key={i} className="card table-wrap">
          <div>
            <span className={`badge ${STYLE[c.decision].cls}`}>{c.decision}</span>{" "}
            <span className="small">{STYLE[c.decision].text(c.n_true_customers)}</span>
          </div>
          <table>
            <thead>
              <tr><th>Record</th><th>Name</th><th>Email</th><th>Phone</th><th>Address</th><th>Created</th><th>Real customer</th></tr>
            </thead>
            <tbody>
              {c.rows.map((r) => (
                <tr key={r.id}>
                  <td className="mono">{r.id}</td>
                  <td>{r.name}</td>
                  <td>{r.email || <span className="muted">none</span>}</td>
                  <td>{r.phone || <span className="muted">none</span>}</td>
                  <td>{r.address}</td>
                  <td>{r.created_at}</td>
                  <td>{c.decision === "Flagged" ? <span className="muted">not decidable</span> : `Customer ${r.true_customer}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </>
  );
}
