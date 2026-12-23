import { useState } from "react";

const ATTACK = "' OR '1'='1";

// Each step matches the backend: the sample app in orchestr/fixtures/vulnerable_app, the verdict rules in
// orchestr/app/services/orchestrator.py and the choices in console/ApprovalPanel.tsx.
export default function RunWalkthrough() {
  const [name, setName] = useState(ATTACK);
  const breaksOut = name.includes("'");

  return (
    <ol className="proof" aria-label="How a run works, using the sample repository">
      <li id="flaw">
        <div>
          <h3>It finds the flaw</h3>
          <p>Semgrep scans the repository. In the bundled sample, a user's name is pasted straight into a SQL query.</p>
          <p>Type a name to see what the database would receive.</p>
        </div>
        <figure>
          <figcaption>users.py, line 6</figcaption>
          <pre><code>{"return db.execute("}<mark>{"\"SELECT * FROM users WHERE name = '%s'\" % name"}</mark>{").fetchall()"}</code></pre>
          <div className="try">
            <label htmlFor="try-name">Name</label>
            <input id="try-name" value={name} maxLength={60} autoComplete="off" spellCheck={false}
              onChange={(e) => setName(e.target.value)} />
            <span className="try-label">The database receives</span>
            <pre data-testid="unsafe-query"><code>{"SELECT * FROM users WHERE name = '"}<mark>{name}</mark>{"'"}</code></pre>
            <p className={breaksOut ? "try-result bad" : "try-result"} role="status">
              {name === ATTACK ? "The condition is now always true, so every user is returned."
                : breaksOut ? "The quote ends the text early. Whatever follows it is read as SQL."
                : "This name is harmless. Add a ' to break out of the text."}
            </p>
          </div>
        </figure>
      </li>

      <li id="patch">
        <div>
          <h3>It writes a small patch</h3>
          <p>The model proposes the smallest change that removes the finding, and you see it as a normal diff.</p>
          <p>Here, the name travels separately from the query, so nothing typed into it can become SQL.</p>
        </div>
        <figure>
          <figcaption>Example patch for users.py</figcaption>
          <pre><code><del>{"- return db.execute(\"SELECT * FROM users WHERE name = '%s'\" % name).fetchall()"}</del><ins>{"+ return db.execute(\"SELECT * FROM users WHERE name = ?\", (name,)).fetchall()"}</ins></code></pre>
          <div className="try">
            <span className="try-label">With your name from above, the database receives</span>
            <pre><code>{"SELECT * FROM users WHERE name = ?"}</code></pre>
            <span className="try-label">and, separately, one plain value</span>
            <pre data-testid="safe-value"><code>{name || " "}</code></pre>
          </div>
        </figure>
      </li>

      <li id="review">
        <div>
          <h3>A separate review tries to reject it</h3>
          <p>A second model call gets the findings, the diff and the code around it. It never sees how the patch's author explained the change.</p>
        </div>
        <dl className="outcomes">
          <div><dt>Approved</dt><dd>The patch goes on to be scanned and tested.</dd></div>
          <div><dt>Changes requested</dt><dd>It goes back to be rewritten with the reviewer's notes, up to 6 attempts by default.</dd></div>
          <div><dt>Rejected</dt><dd>The run stops. There is nothing to approve.</dd></div>
        </dl>
      </li>

      <li id="tests">
        <div>
          <h3>The patch has to prove itself</h3>
          <p>Tests run in a sandbox with no network. A patch is called verified only when all four of these hold.</p>
          <p>A check that can't run counts against the patch, never for it.</p>
        </div>
        <ul className="checks">
          <li><b>The review approved it</b><span>Passing tests can't overrule a reviewer.</span></li>
          <li><b>The code is exactly the reviewed diff</b><span>Nothing else changed on the way to the tests.</span></li>
          <li><b>A fresh scan comes back clean</b><span>If some findings remain, the patch is labelled a partial fix.</span></li>
          <li><b>The repository's own tests pass</b><span>For the sample, that's <code>tests/test_app.py</code>.</span></li>
        </ul>
      </li>

      <li id="approval">
        <div>
          <h3>Then it waits for you</h3>
          <p>You get the diff, the review and the test output. Your approval covers that exact patch and no other.</p>
        </div>
        <dl className="outcomes">
          <div><dt>Create pull request</dt><dd>Pushes a new <code>conduit/*</code> branch and opens a pull request.</dd></div>
          <div><dt>Push branch only</dt><dd>Pushes the branch and leaves the pull request to you.</dd></div>
          <div><dt>Keep local patch</dt><dd>Pushes nothing. The patch stays where CONDUIT runs.</dd></div>
          <div><dt>Discard patch</dt><dd>Pushes nothing and drops the patch.</dd></div>
        </dl>
      </li>
    </ol>
  );
}
