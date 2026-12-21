const PRINCIPLES = [
  {
    title: "Surgical Patches",
    desc: "Minimal unified diffs constrained to flagged AST findings.",
  },
  {
    title: "Adversarial Review",
    desc: "Independent audit over findings and diff before testing.",
  },
  {
    title: "Zero-Network Sandbox",
    desc: "Tests execute in network-disabled containers with dropped caps.",
  },
  {
    title: "Protected Branches",
    desc: "Publishes only to conduit/* branches after explicit approval.",
  },
];

export default function ArchitecturePrinciples() {
  return (
    <section id="principles-section">
      <div className="principles-grid">
        {PRINCIPLES.map((p, idx) => (
          <div key={idx} className="principle-card">
            <h3>{p.title}</h3>
            <p>{p.desc}</p>
          </div>
        ))}
      </div>
    </section>
  );
}
