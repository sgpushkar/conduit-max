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
    <main className="landing login">
      <div className="landing-first">
        <div className="landing-word" aria-hidden>CONDUIT</div>
        <div className="stage">
          <div className="stage-top">
            <a className="login-back" href="#"><ArrowLeft size={16} aria-hidden /> Back to home</a>
          </div>
          <div className="login-body">
            <div className="login-intro">
              <h1 ref={heading} tabIndex={-1} className="pixel">Sign in<span className="sr-only"> to CONDUIT</span></h1>
              <p>GitHub access lets CONDUIT read your repositories and open a pull request. It pushes nothing until you approve the patch.</p>
            </div>
            <div className="login-card">
              {error && <div className="alert-error" role="alert">{error}</div>}
              {sampleOnly && <p className="login-note">This server only scans the sample repository for now, even when you sign in.</p>}
              <SignInOptions oauthConfigured={oauthConfigured} onSuccess={onSuccess} />
              <section className="login-guest">
                <h2>No GitHub account?</h2>
                <p>Run CONDUIT on its bundled sample repository. Your own repositories need a sign-in.</p>
                <GuestButton onSuccess={onSuccess} />
              </section>
            </div>
          </div>
        </div>
      </div>
    </main>
  );
}
