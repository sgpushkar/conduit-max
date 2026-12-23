import { useEffect, useRef } from "react";
import { ArrowLeft } from "lucide-react";
import GuestButton from "./GuestButton";
import SignInOptions from "./SignInOptions";

interface LoginPageProps {
  oauthConfigured: boolean;
  sampleOnly: boolean;
  error: string;
  onSuccess: () => void;
}

export default function LoginPage({ oauthConfigured, sampleOnly, error, onSuccess }: LoginPageProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);

  return (
    <main className="login">
      <a className="login-back" href="#"><ArrowLeft size={16} aria-hidden /> CONDUIT</a>
      <div className="login-body">
        <h1 ref={heading} tabIndex={-1}>Sign in to CONDUIT</h1>
        <p>GitHub access lets CONDUIT read your repositories and open a pull request. It pushes nothing until you approve the patch.</p>
        {error && <div className="alert-error" role="alert">{error}</div>}
        {sampleOnly && <p className="login-note">This server only scans the sample repository for now, even when you sign in.</p>}
        <SignInOptions oauthConfigured={oauthConfigured} onSuccess={onSuccess} />
        <section className="login-guest">
          <h2>No GitHub account?</h2>
          <p>Run CONDUIT on its bundled sample repository. Your own repositories need a sign-in.</p>
          <GuestButton onSuccess={onSuccess} />
        </section>
      </div>
    </main>
  );
}
