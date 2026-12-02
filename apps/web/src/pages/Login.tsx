import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { BrandMark } from "../components/Icons";
import { Segmented } from "../components/ui";
import { api } from "../services/api";
import { useAuth } from "../stores/auth";

export default function Login() {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const setSession = useAuth((s) => s.setSession);
  const nav = useNavigate();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      const r = mode === "login"
        ? await api.login(email, password)
        : await api.register(email, password, name);
      setSession(r.token, r.user);
      nav("/");
    } catch (e: any) {
      setErr(Array.isArray(e.detail) ? e.detail.map((d: any) => d.msg).join(", ") : e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <div className="login-wrap">
        <div className="login-header">
          <BrandMark size={40} />
          <h1>ArchSim</h1>
          <p className="muted">System architecture modeling, discrete-event simulation, and infrastructure capacity planning.</p>
        </div>

        <form className="card login-card" onSubmit={submit}>
          <Segmented
            value={mode}
            onChange={(v) => { setMode(v as "login" | "register"); setErr(null); }}
            options={[
              { id: "login", label: "Sign in" },
              { id: "register", label: "Create account" },
            ]}
          />

          <div className="login-fields">
            {mode === "register" && (
              <label className="field-stack">
                <span>Full name</span>
                <input
                  value={name}
                  placeholder="Alex Chen"
                  autoComplete="name"
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
            )}

            <label className="field-stack">
              <span>Email</span>
              <input
                type="email"
                required
                placeholder="you@company.com"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>

            <label className="field-stack">
              <span>Password</span>
              <input
                type="password"
                required
                minLength={8}
                placeholder="Minimum 8 characters"
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
          </div>

          {err && <div className="issue error">{err}</div>}

          <button className="btn primary lg wide" disabled={busy}>
            {busy ? "Please wait…" : mode === "login" ? "Continue" : "Create account"}
          </button>
        </form>
      </div>
    </div>
  );
}
