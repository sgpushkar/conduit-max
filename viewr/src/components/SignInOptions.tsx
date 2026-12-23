import { FormEvent, useState } from "react";
import { ExternalLink, Github, Key, Loader2 } from "lucide-react";
import { API, tokenLogin } from "../lib/api";

interface SignInOptionsProps {
  oauthConfigured: boolean;
  onSuccess: () => void;
}

export default function SignInOptions({ oauthConfigured, onSuccess }: SignInOptionsProps) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!token.trim()) return;
    setBusy(true);
    setError("");
    try {
      await tokenLogin(token.trim());
    } catch (err) {
      setError(err instanceof TypeError ? "The CONDUIT server did not respond. Check that it is running, then try again."
        : err instanceof Error ? err.message : "GitHub did not accept this token.");
      setBusy(false);
      return;
    }
    setToken("");
    setBusy(false);
    onSuccess();
  };

  const form = (
    <form onSubmit={submit} className="token-form">
      <div className="input-label">
        <label htmlFor="input-gh-pat">Personal access token</label>
        <a className="link-button" target="_blank" rel="noreferrer"
          href="https://github.com/settings/tokens/new?scopes=repo,read:user&description=CONDUIT-Security-Remediation">
          Create one on GitHub <ExternalLink size={12} aria-hidden />
        </a>
      </div>
      <div className="input-box-wrapper">
        <Key size={14} className="input-icon" aria-hidden />
        <input id="input-gh-pat" type="password" autoComplete="off" className="text-input"
          placeholder="ghp_… or github_pat_…" value={token} disabled={busy}
          aria-invalid={!!error} aria-describedby={error ? "token-error" : undefined}
          onChange={(e) => setToken(e.target.value)} />
      </div>
      {error && <div id="token-error" className="alert-error" role="alert">{error}</div>}
      <button type="submit" id="btn-submit-token" disabled={busy || !token.trim()}
        className={oauthConfigured ? "btn-secondary" : "btn-primary"}>
        {busy && <Loader2 size={14} className="spin" aria-hidden />}
        {busy ? "Signing in…" : "Sign in with token"}
      </button>
    </form>
  );

  if (oauthConfigured) return (
    <div className="sign-in-options">
      <a className="btn-primary" id="btn-oauth-continue" href={`${API}/auth/github/login`}>
        <Github size={18} aria-hidden /> Continue with GitHub
      </a>
      <details>
        <summary>Use a personal access token instead</summary>
        {form}
      </details>
    </div>
  );

  return (
    <div className="sign-in-options">
      {form}
      <details>
        <summary>Set up one-click GitHub sign-in</summary>
        <p>
          Create a GitHub OAuth app with the callback URL <code>http://localhost:8000/auth/github/callback</code>,
          then add <code>GITHUB_CLIENT_ID</code> and <code>GITHUB_CLIENT_SECRET</code> to <code>orchestr/.env</code> and
          restart the server.
        </p>
      </details>
    </div>
  );
}
