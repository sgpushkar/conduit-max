import { useState } from "react";
import { guestLogin } from "../lib/api";

export default function GuestButton({ onSuccess }: { onSuccess: () => void }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const start = async () => {
    setBusy(true);
    setFailed(false);
    try {
      await guestLogin();
    } catch {
      setFailed(true);
      setBusy(false);
      return;
    }
    onSuccess();
  };

  return (
    <>
      <button type="button" className="btn-secondary" onClick={start} disabled={busy}>
        {busy ? "Opening the sample…" : "Try the sample repository"}
      </button>
      {failed && <div className="alert-error" role="alert">Could not start a guest session. Check that the CONDUIT server is running, then try again.</div>}
    </>
  );
}
