"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis, Legend } from "recharts";
import { Cpu, Flag, ShieldCheck, ShieldX, Terminal, Send, FlaskConical, CheckCircle2, XCircle, Radio } from "lucide-react";
import { API, j } from "../lib/api";

const COLORS: Record<string, string> = { VER: "#00D2BE", NOR: "#FF8000", LEC: "#FF2800", HAM: "#C9CED8" };
const DRIVERS = ["VER", "NOR", "LEC", "HAM"];
const KW = /\b(import|from|def|return|for|in|if|else|and|or|not|True|False|None|lambda)\b/g;

function Code({ src }: { src: string }) {
  return <pre className="text-[11px] leading-5 whitespace-pre-wrap">{src.split("\n").map((ln, i) => {
    const c = ln.indexOf("#");
    const body = c >= 0 ? ln.slice(0, c) : ln;
    const parts = body.split(KW);
    return <div key={i}><span className="text-slate-600 mr-2 select-none">{String(i + 1).padStart(2)}</span>
      {parts.map((p, k) => k % 2 === 1 ? <span key={k} className="text-papaya">{p}</span> : <span key={k}>{p.split(/("[^"]*"|'[^']*')/).map((q, m) => m % 2 === 1 ? <span key={m} className="text-rbcyan">{q}</span> : q)}</span>)}
      {c >= 0 && <span className="text-slate-500">{ln.slice(c)}</span>}</div>;
  })}</pre>;
}

export default function Page() {
  const [sessions, setSessions] = useState<any[]>([]);
  const [scenarios, setScenarios] = useState<any[]>([]);
  const [metrics, setMetrics] = useState<any>(null);
  const [laps, setLaps] = useState<any[]>([]);
  const [lap, setLap] = useState(18);
  const [trace, setTrace] = useState<any[]>([]);
  const [question, setQuestion] = useState("");
  const [steps, setSteps] = useState<any[]>([]);
  const [final, setFinal] = useState<any>(null);
  const [running, setRunning] = useState(false);
  const [harbor, setHarbor] = useState<any>(null);
  const esRef = useRef<EventSource | null>(null);

  useEffect(() => {
    j("/sessions").then(setSessions).catch(() => {}); j("/scenarios").then(setScenarios).catch(() => {});
    j("/laps").then(setLaps).catch(() => {}); j("/harbor/results").then(setHarbor).catch(() => {}); j("/metrics").then(setMetrics).catch(() => {});
  }, []);

  useEffect(() => {
    Promise.all(DRIVERS.map((d) => j(`/telemetry?driver=${d}&lap=${lap}&channels=speed,throttle,brake&max_points=300`))).then((all) => {
      const rows: any[] = [];
      all[0].t.forEach((t: number, i: number) => {
        const r: any = { t };
        all.forEach((a: any, k: number) => { r[DRIVERS[k]] = a.channels.speed[i]; r[DRIVERS[k] + "_thr"] = a.channels.throttle[i]; r[DRIVERS[k] + "_brk"] = a.channels.brake[i] * 100; });
        rows.push(r);
      });
      setTrace(rows);
    }).catch(() => {});
  }, [lap]);

  const lapRows = useMemo(() => {
    const byLap: Record<number, any> = {};
    laps.forEach((l) => { byLap[l.lap] = { ...(byLap[l.lap] ?? { lap: l.lap }), [l.driver]: l.is_pit_in || l.is_pit_out ? null : l.lap_time_s }; });
    return Object.values(byLap);
  }, [laps]);


  const flagged = useMemo(() => {
    const r = final?.execution?.result ?? {};
    return [...(r.cliffs ?? []).map((c: any) => ({ ...c, label: "CLIFF" })), ...(r.dropouts ?? []).map((c: any) => ({ ...c, label: "DROPOUT" })),
      ...(r.derates ?? []).map((c: any) => ({ ...c, label: "ERS" }))];
  }, [final]);

  const ask = useCallback((q: string) => {
    esRef.current?.close(); setQuestion(q); setSteps([]); setFinal(null); setRunning(true);
    const es = new EventSource(`${API}/stream/analyze?q=${encodeURIComponent(q)}`); esRef.current = es;
    es.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (e.type === "final") { setFinal(e.analysis); const dl = e.analysis.execution?.result?.dropouts?.[0]?.lap ?? e.analysis.execution?.result?.derates?.[0]?.lap ?? e.analysis.execution?.result?.cliffs?.[0]?.lap; if (dl) setLap(dl); }
      else setSteps((s) => [...s, e]);
    };
    es.addEventListener("done", () => { es.close(); setRunning(false); j("/metrics").then(setMetrics).catch(() => {}); });
    es.onerror = () => { es.close(); setRunning(false); };
  }, []);

  const blocked = final?.status === "BLOCKED";
  return (
    <main className="p-3 max-w-[1700px] mx-auto space-y-3">
      {/* TOP BAR */}
      <header className="panel p-3 flex flex-wrap items-center gap-3">
        <Flag className="text-papaya" size={18} /><b className="tracking-widest text-papaya">PITWALL-MCP</b>
        <select className="bg-black/50 border border-white/15 rounded px-2 py-1 text-xs">{sessions.map((s) => <option key={s.session_id}>{s.name}</option>)}</select>
        <span className="text-xs px-2 py-1 rounded-full bg-rbcyan/10 border border-rbcyan/40 text-rbcyan flex items-center gap-1 glow-ok"><Cpu size={12} />{metrics?.engine ?? "…"} · {metrics?.avg_llm_ms ?? 0} ms</span>
        <div className="flex flex-wrap gap-2 ml-auto">{scenarios.map((s) => <button key={s.id} disabled={running} className="pill disabled:opacity-40" onClick={() => ask(s.question)}>{s.label}</button>)}</div>
      </header>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (question.length > 2) ask(question); }}>
        <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder='pitwall analyze "Compare Verstappen vs Norris braking points Turn 1 Lap 18"'
          className="flex-1 bg-black/50 border border-white/15 rounded px-3 py-2 text-xs outline-none focus:border-papaya" />
        <button disabled={running} className="px-4 rounded bg-papaya/20 border border-papaya text-papaya text-xs flex items-center gap-2 disabled:opacity-40"><Send size={14} />ANALYZE</button>
      </form>

      <div className="grid grid-cols-12 gap-3">
        {/* LEFT CANVAS */}
        <section className="panel p-3 col-span-12 xl:col-span-7 space-y-4">
          <div className="text-xs tracking-widest text-slate-400 flex items-center gap-2"><Radio size={14} />LAP TIME DELTA — pit laps hidden, anomalies glow</div>
          <div className="h-56"><ResponsiveContainer><LineChart data={lapRows}>
            <CartesianGrid stroke="#ffffff10" /><XAxis dataKey="lap" stroke="#667" fontSize={10} /><YAxis domain={[(m: number) => Math.floor(m * 10) / 10 - 0.2, (m: number) => Math.ceil(m * 10) / 10 + 0.2]} tickFormatter={(v: number) => v.toFixed(1)} stroke="#667" fontSize={10} />
            <Tooltip contentStyle={{ background: "#0b0d12", border: "1px solid #ffffff20", fontSize: 11 }} /><Legend wrapperStyle={{ fontSize: 11 }} />
            {DRIVERS.map((d) => <Line key={d} dataKey={d} stroke={COLORS[d]} dot={false} strokeWidth={1.6} connectNulls={false} isAnimationActive={false} />)}
            {flagged.map((f: any, i: number) => { const row: any = lapRows.find((r: any) => r.lap === f.lap); const y = row?.[f.driver]; return y ? <ReferenceDot key={i} x={f.lap} y={y} r={8} fill={f.label === "CLIFF" ? "#FF2800" : "#FFB800"} stroke="#fff" label={{ value: f.label, fill: "#fff", fontSize: 10, position: "top" }} /> : null; })}
          </LineChart></ResponsiveContainer></div>
          <div className="flex items-center gap-3 text-xs"><span className="text-slate-400 tracking-widest">SPEED / THROTTLE / BRAKE TRACE</span>
            <label>Lap <input type="number" min={1} max={25} value={lap} onChange={(e) => setLap(+e.target.value)} className="w-14 bg-black/50 border border-white/15 rounded px-1" /></label>
            <span className="text-slate-500">gaps = sensor dropout (NaN)</span></div>
          <div className="h-52"><ResponsiveContainer><LineChart data={trace}>
            <CartesianGrid stroke="#ffffff10" /><XAxis dataKey="t" stroke="#667" fontSize={10} tickFormatter={(v: number) => v.toFixed(0)} /><YAxis stroke="#667" fontSize={10} />
            <Tooltip contentStyle={{ background: "#0b0d12", border: "1px solid #ffffff20", fontSize: 11 }} />
            {DRIVERS.map((d) => <Line key={d} dataKey={d} stroke={COLORS[d]} dot={false} strokeWidth={1.3} connectNulls={false} isAnimationActive={false} />)}
          </LineChart></ResponsiveContainer></div>
          <div className="h-24"><ResponsiveContainer><LineChart data={trace}>
            <XAxis dataKey="t" hide /><YAxis hide domain={[0, 100]} />
            {DRIVERS.map((d) => <Line key={d + "b"} dataKey={d + "_brk"} stroke={COLORS[d]} dot={false} strokeWidth={1.2} isAnimationActive={false} type="stepAfter" />)}
            {DRIVERS.map((d) => <Line key={d + "t"} dataKey={d + "_thr"} stroke={COLORS[d]} strokeOpacity={0.35} dot={false} strokeWidth={1} connectNulls={false} isAnimationActive={false} />)}
          </LineChart></ResponsiveContainer></div>
          <div className="text-[10px] text-slate-500">Bottom strip: solid step = brake, faint = throttle.</div>
        </section>

        {/* RIGHT CANVAS */}
        <section className="panel p-3 col-span-12 xl:col-span-5 space-y-3">
          <div className="text-xs tracking-widest text-slate-400 flex items-center gap-2"><Terminal size={14} />AGENT STREAM · Strategist → Coder → Judge</div>
          <div className="bg-black/50 rounded p-2 h-40 overflow-auto scroll text-[11px] space-y-1">
            {!steps.length && <div className="text-slate-600">Pick a scenario…</div>}
            {steps.map((s, i) => <div key={i} className="flex gap-2"><span className="text-papaya w-28 shrink-0 truncate">[{s.agent ?? s.type}]</span>
              <span>{s.message ?? (s.type === "llm" ? `${s.provider} ${s.latency_ms} ms` : s.type === "failover" ? `429 → ${s.to}` : "")}</span></div>)}
            {running && <div className="text-rbcyan animate-pulse">▍</div>}
          </div>
          {final && <div className="flex flex-wrap gap-2 text-xs">
            <span className={`px-2 py-1 rounded-full border flex items-center gap-1 ${final.ast.safe ? "border-rbcyan text-rbcyan glow-ok" : "border-crimson text-crimson glow-bad"}`}>{final.ast.safe ? <ShieldCheck size={12} /> : <ShieldX size={12} />}{final.ast.safe ? "AST SAFE" : "AST BLOCKED"}</span>
            <span className="px-2 py-1 rounded-full border border-white/20">{final.status} · {final.execution.duration_ms} ms exec · {final.total_ms} ms total</span>
            {final.verdict && <span className={`px-2 py-1 rounded-full border ${final.verdict.verified ? "border-rbcyan text-rbcyan" : "border-crimson text-crimson"}`}>{final.verdict.verified ? "JUDGE VERIFIED" : "JUDGE REJECTED"}</span>}</div>}
          <div className="text-xs tracking-widest text-slate-400">GENERATED PYTHON</div>
          <div className="bg-black/60 rounded p-2 h-56 overflow-auto scroll">{final ? <Code src={final.code} /> : <span className="text-slate-600 text-xs">—</span>}</div>
          {blocked && <div className="text-xs text-crimson border border-crimson/50 rounded p-2 glow-bad">{final.ast.violations.map((v: string) => <div key={v}>✖ {v}</div>)}</div>}
          {final?.execution?.result && <><div className="text-xs tracking-widest text-slate-400">SANDBOX RESULT</div>
            <pre className="bg-black/60 rounded p-2 text-[11px] max-h-40 overflow-auto scroll text-rbcyan">{JSON.stringify(final.execution.result, null, 2)}</pre></>}
          {final?.verdict && <div className="text-[11px] space-y-0.5">{final.verdict.checks.map((c: any) => <div key={c.name} className="flex items-center gap-1">{c.passed ? <CheckCircle2 size={12} className="text-rbcyan" /> : <XCircle size={12} className="text-crimson" />}{c.name}: <span className="text-slate-400">exp {JSON.stringify(c.expected)} / got {JSON.stringify(c.actual)}</span></div>)}</div>}
        </section>
      </div>

      {/* BOTTOM STRIP */}
      <section className="panel p-3">
        <div className="text-xs tracking-widest text-slate-400 flex items-center gap-2 mb-2"><FlaskConical size={14} />HARBOR DETERMINISTIC BENCHMARK {harbor?.available && <span className="text-rbcyan">score {harbor.score}</span>}</div>
        {!harbor?.available && <div className="text-xs text-slate-500">Run ./harbor_eval/run_harbor.sh</div>}
        <div className="grid grid-cols-2 xl:grid-cols-4 gap-2">{harbor?.tasks?.map((t: any) => (
          <div key={t.task} className={`rounded border p-2 text-[11px] ${t.passed ? "border-rbcyan/40" : "border-crimson/60"}`}>
            <div className="flex items-center gap-1 mb-1">{t.passed ? <CheckCircle2 size={13} className="text-rbcyan" /> : <XCircle size={13} className="text-crimson" />}<b>{t.task}</b>{t.tolerance_s && <span className="ml-auto text-papaya">±{t.tolerance_s}s</span>}</div>
            {t.assertions.map((a: any) => <div key={a.name} className={a.passed ? "text-slate-400" : "text-crimson"}>{a.passed ? "✓" : "✗"} {a.name.replace("test_", "")}</div>)}</div>))}</div>
      </section>
    </main>
  );
}
