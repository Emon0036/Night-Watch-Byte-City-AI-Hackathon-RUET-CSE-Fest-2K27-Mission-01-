import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { checks, readFixture, replay, type Body, type Fixture, type Result } from "./replay";
import "./style.css";

const tabs = ["Event stream","Rules","Accounts","Tests"] as const;
const local = ["localhost","127.0.0.1","[::1]"].includes(location.hostname);
function record(v: unknown): Body {
  return v !== null && typeof v === "object" && !Array.isArray(v) ? v as Body : {};
}
function list(v: unknown): Body[] { return Array.isArray(v) ? v.map(record) : []; }
const taka = (v: unknown) => typeof v === "number" ? "৳ " + v.toLocaleString("en-US") : "—";

function App() {
  const [health,setHealth] = useState(false);
  const [fixture,setFixture] = useState<Fixture>();
  const [tab,setTab] = useState<typeof tabs[number]>("Event stream");
  const [selected,setSelected] = useState<number>();
  const [results,setResults] = useState<Record<number,Result>>({});
  const [id,setId] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  useEffect(() => {
    fetch("/health",{signal:AbortSignal.timeout(3000)}).then(r => r.json()).then(v => setHealth(v.status==="ok")).catch(()=>setHealth(false));
  },[]);
  const rows = fixture?.deliveries ?? [];
  const body = (i:number) => id ? results[i]?.body : rows[i]?.body;
  const current = selected === undefined ? undefined : rows[selected];
  const passed = rows.filter((d,i) => results[i]?.body && checks(d,results[i]).every(c=>c[1])).length;
  const config = record(rows[0]?.event.config);
  const accounts = list(config.accounts);
  const rulesets = rows.map((d,i)=>({d,i,r:record(d.event.type==="SESSION_START"?record(d.event.config).rules:d.event.rules)}))
    .filter(x => Array.isArray(x.r.rules));
  async function run() {
    if (!fixture || busy || !local) return;
    setBusy(true); setResults({}); setError("");
    const session = "demo-"+crypto.randomUUID();
    setId(session);
    try { await replay(fixture,session,(d,r) => {
      const i = fixture.deliveries.indexOf(d);
      setResults(old=>({...old,[i]:r}));
    }); } catch(e) { setError(String(e)); } finally { setBusy(false); }
  }
  return <main>
    <header><div><small>BYTE CITY / SYNTHETIC BANKING</small><h1>Night Watch</h1></div>
      <span className={health?"online":"offline"}>{health?"API online":"API offline"}</span></header>
    <section className="toolbar"><div><strong>{fixture?.night ?? "Practice session"}</strong>
      <p>{id ? "Local replay · "+id : "Reference mode"}</p></div>
      <label className="button">Import fixture<input type="file" accept=".json,application/json" disabled={busy} onChange={async e=>{
        const input=e.currentTarget, file=input.files?.[0]; input.value="";
        if (!file) return;
        try { const f=await readFixture(file);setFixture(f);setSelected(undefined);setId("");setResults({});setError(""); }
        catch(e) {setError(String(e));}
      }}/></label>
      <button disabled={!fixture || busy || !local || !health} onClick={run}>{busy?"Replaying…":"Run local replay"}</button>
      <button disabled={!fixture||busy} onClick={()=>{setFixture(undefined);setResults({});setId("");setSelected(undefined);setError("");}}>Clear</button>
    </section>
    {error && <p role="alert">{error}</p>}
    <section className="metrics">{["Events","APPROVE","HOLD","DECLINE","ACK"].map(k=><article key={k}><small>{k}</small><b>{k==="Events"?rows.length:rows.filter((_,i)=>body(i)?.decision===k).length}</b></article>)}</section>
    <nav>{tabs.map(t=><button key={t} aria-pressed={tab===t} onClick={()=>setTab(t)}>{t}</button>)}</nav>
    {!fixture ? <section><h2>Open a practice night</h2><p>Import Night_Watch_Night_0.json to inspect expected decisions or replay against a local API.</p></section> :
    tab==="Event stream" ? <section><h2>Event stream</h2><div className="scroll"><table><thead><tr>{["Seq","Time (+06)","Arrival","Event","Amount","Decision","Reason","HTTP","Latency"].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
      {rows.map((d,i)=><tr key={i}><td><button onClick={()=>setSelected(i)} aria-label={"Inspect sequence "+d.event.seq}>{d.event.seq}</button></td><td>{d.event.ts.slice(11,19)}</td><td>{results[i]?.arrival??"—"}</td>
      <td>{d.event.type}</td><td>{taka(d.event.amount)}</td><td className={String(body(i)?.decision)}>{String(body(i)?.decision??(results[i]?.error?"Error":results[i]?"Pending":"Queued"))}</td><td>{String(body(i)?.reason_codes??"—")}</td><td>{id?results[i]?.status??"—":d.status}</td><td>{results[i]?.ms?.toFixed(1)??"—"} {results[i]?.ms!==undefined?"ms":""}</td></tr>)}</tbody></table></div>
      {current && selected!==undefined && <details open><summary>Sequence {current.event.seq} details</summary><pre>{JSON.stringify({input:current.event,reference:current.body,actual:results[selected]},null,2)}</pre></details>}</section> :
    tab==="Rules" ? <section><h2>Rule updates</h2>{rulesets.map(({d,i,r})=><article key={i}><h3>{String(r.version)} · Sequence {d.event.seq}</h3>
      <p>{id ? (results[i]?.status===200?"Installed":results[i]?.status===422?"Compilation failed":"Awaiting response"):"Reference ruleset"}</p>
      {list(r.rules).map(rule=><details key={String(rule.id)}><summary>{String(rule.id)} · Priority {String(rule.priority)} · {rule.enabled?"Enabled":"Disabled"}</summary><p>{String(rule.text)}</p></details>)}</article>)}</section> :
    tab==="Accounts" ? <section><h2>Account activity</h2>{accounts.map(account=><article key={String(account.account_id)}><h3>{String(account.account_id)}</h3><p>Opening balance {taka(account.balance)}</p>
      {rows.map((d,i)=>d.event.account_id===account.account_id && body(i)?.balance_after!==undefined ? <p key={i}>Seq {d.event.seq} · {String(body(i)?.decision)} · Available {taka(body(i)?.balance_after)} {list(body(i)?.actions).map(a=>String(a.type)).join(" ")} {d.event.rail==="INTERNAL"?"· To "+String(record(d.event.counterparty).account_id):""}</p>:null)}</article>)}
      {rows.filter(d=>d.event.type==="ANALYST_VERDICT").map(d=><p key={d.event.seq}>Seq {d.event.seq} · {String(d.event.verdict)} on seq {String(d.event.ref_seq)}</p>)}</section> :
    <section><h2>Practice checks</h2><p>{id ? passed+" / "+rows.length+" deliveries passed" : "Run the local replay to compare actual responses."} · Practice fixture only</p>
      {rows.map((d,i)=><details key={i}><summary>Seq {d.event.seq} · {results[i]?.error??(results[i]?.body?(checks(d,results[i]).every(c=>c[1])?"Passed":"Failed"):"Awaiting replay")}</summary>
        {checks(d,results[i]).map(([key,ok])=><p key={key}>{key} · {ok?"Pass":"Fail"}</p>)}<pre>{JSON.stringify({reference:d.body,actual:results[i]?.body},null,2)}</pre></details>)}</section>}
  </main>;
}
createRoot(document.getElementById("root")!).render(<App/>);
