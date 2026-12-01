import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";
import { useAuth } from "../stores/auth";

export default function Login() {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const setSession = useAuth((s) => s.setSession);
  const nav = useNavigate();
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      const r = mode === "login" ? await api.login(email, password) : await api.register(email, password, name);
      setSession(r.token, r.user);
      nav("/");
    } catch (e: any) { setErr(Array.isArray(e.detail) ? e.detail.map((d: any) => d.msg).join(", ") : e.message); }
  };
  return (
    <div className="login">
      <form className="card login-card" onSubmit={submit}>
        <div className="brand big"><span className="logo">◭</span> ArchSim AI</div>
        <p className="muted small">Design, simulate and explain distributed and AI-native systems.</p>
        {mode === "register" && <label className="field"><span>name</span><input value={name} onChange={(e) => setName(e.target.value)} /></label>}
        <label className="field"><span>email</span><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label className="field"><span>password</span><input type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {err && <div className="bad small">{err}</div>}
        <button className="btn primary wide">{mode === "login" ? "Sign in" : "Create account"}</button>
        <button type="button" className="btn ghost wide" onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "New here? Create an account" : "Have an account? Sign in"}</button>
      </form>
    </div>
  );
}
