import { FormEvent, useState } from "react";
import { api } from "../api";
import { ErrorNote, Field, useAction } from "../components/ui";
import Logo from "../components/Logo";

export default function Login({ onDone }: { onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      await api.post("/api/auth/login", { username, password });
      onDone();
    });
  };
  return (
    <div className="center">
      <form className="login-card stack" onSubmit={submit}>
        <div className="brand">
          <Logo /> EPG Alligator
        </div>
        <Field label="Username">
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" spellCheck={false} autoFocus />
        </Field>
        <Field label="Password">
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </Field>
        <ErrorNote error={error} />
        <button className="btn primary" disabled={busy}>
          Log in
        </button>
      </form>
    </div>
  );
}
