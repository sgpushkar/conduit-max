import { Shield } from "lucide-react";
import GuestButton from "./GuestButton";
import RunWalkthrough from "./RunWalkthrough";

export default function LandingPage({ onSuccess }: { onSuccess: () => void }) {
  return (
    <div className="landing">
      <div className="landing-first">
      <div className="landing-word" aria-hidden>CONDUIT</div>
      <div className="stage">
        <header className="stage-top">
          <span className="stage-brand"><Shield size={18} aria-hidden /> CONDUIT</span>
          <nav aria-label="How a run works">
            <a href="#flaw">Flaw</a>
            <a href="#patch">Patch</a>
            <a href="#review">Review</a>
            <a href="#tests">Tests</a>
            <a href="#approval">Approval</a>
          </nav>
          <a className="btn-primary" href="#sign-in">Sign in</a>
        </header>

        <div className="stage-hero">
          <h1><span className="pixel">Find the flaw.</span> <span>Prove the fix.</span></h1>
          <div className="stage-intro">
            <p>CONDUIT finds security flaws in your code and writes the patch. It calls a patch verified only after a separate review, a fresh scan and your own tests agree.</p>
            <div className="landing-actions">
              <a className="btn-primary" href="#sign-in">Scan a repository</a>
              <GuestButton onSuccess={onSuccess} />
            </div>
          </div>
          <a className="finding-card" href="#flaw">
            <code>{"\"SELECT * FROM users\n WHERE name = "}<mark>{"'%s'\" % name"}</mark></code>
            <b>SQL injection</b>
            <span>users.py, line 6, in the bundled sample repository</span>
          </a>
        </div>

        <dl className="stage-facts">
          <div><dt>stages in every run</dt><dd>7</dd></div>
          <div><dt>attempts at a patch, by default</dt><dd>6</dd></div>
          <div><dt>network access while tests run</dt><dd>0</dd></div>
          <div><dt>person who must approve: you</dt><dd>1</dd></div>
        </dl>
      </div>
      </div>

      <main className="run">
        <h2 className="pixel">One run, start to finish</h2>
        <RunWalkthrough />

        <section className="server">
          <div>
            <h2 className="pixel">It can check your server too</h2>
            <p>Secure code can still sit behind an open port. Run one script on a server you own and add its report to a scan.</p>
            <p>The script only reads. It installs nothing, writes no files and makes no network calls, and you can read the report before you share it.</p>
          </div>
          <figure>
            <figcaption>On your server</figcaption>
            <pre><code>sudo bash server_check.sh --expected-port 8000 nginx.service &gt; my-server.txt</code></pre>
            <dl className="outcomes">
              <div><dt>Open ports</dt><dd>Every one you didn't say you meant to open.</dd></div>
              <div><dt>Firewall and web proxy</dt><dd>The rules in force and where traffic is sent.</dd></div>
              <div><dt>Deployed version</dt><dd>Whether the server has the commit you scanned, if you name your app's folder.</dd></div>
            </dl>
          </figure>
        </section>
      </main>

      <section className="closing">
        <h2 className="pixel">See it on your own code</h2>
        <p>Sign in with GitHub to scan a repository, or watch a run on the sample first.</p>
        <div className="landing-actions">
          <a className="btn-primary" href="#sign-in">Scan a repository</a>
          <GuestButton onSuccess={onSuccess} />
        </div>
      </section>
    </div>
  );
}
