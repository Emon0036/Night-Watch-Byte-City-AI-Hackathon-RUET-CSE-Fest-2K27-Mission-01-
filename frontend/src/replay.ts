export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type Body = Record<string, Json>;
export type Event = Body & { seq: number; type: string; ts: string; session_id: string };
export type Delivery = { event: Event; status: number; body: Body; block?: number };
export type Fixture = { night: string; deliveries: Delivery[]; waves: { order: number[] }[] };
export type Result = { arrival: number; status?: number; ms?: number; body?: Body; error?: string };

function object(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

export async function readFixture(file: File): Promise<Fixture> {
  if (file.size > 2_000_000) throw Error("Choose a fixture smaller than 2 MB.");
  const f = JSON.parse(await file.text());
  if (!object(f) || typeof f.night !== "string" || !Array.isArray(f.deliveries) ||
      !f.deliveries.length || f.deliveries.length > 2000 || !Array.isArray(f.waves))
    throw Error("Expected a Night Watch fixture with up to 2,000 deliveries.");
  for (const d of f.deliveries) {
    if (!object(d) || !object(d.event) || !Number.isInteger(d.event.seq) ||
        typeof d.event.type !== "string" || typeof d.event.ts !== "string" ||
        typeof d.event.session_id !== "string" || !object(d.body) || !Number.isInteger(d.status))
      throw Error("A delivery is missing its event, HTTP status, or response.");
  }
  const fixture = f as Fixture;
  if (!fixture.waves.every(w => w && Array.isArray(w.order) && w.order.every(Number.isInteger)))
    throw Error("Invalid arrival wave.");
  batches(fixture);
  return fixture;
}

export function batches(f: Fixture): Delivery[][] {
  const seen = new Set<number>();
  const result: Delivery[][] = [];
  for (const d of f.deliveries) {
    if (d.block === undefined) result.push([d]);
    else if (!seen.has(d.block)) {
      seen.add(d.block);
      const members = f.deliveries.filter(row => row.block === d.block);
      const order = f.waves[d.block]?.order;
      if (!order || members.length !== order.length || new Set(order).size !== order.length)
        throw Error("Wave does not match its deliveries.");
      result.push(order.map(seq => {
        const row = members.find(row => row.event.seq === seq);
        if (!row) throw Error("Wave references a missing delivery.");
        return row;
      }));
    }
  }
  return result;
}

function canonical(v: Json | undefined): string {
  if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
  if (v && typeof v === "object")
    return "{" + Object.keys(v).sort().map(k => JSON.stringify(k) + ":" + canonical(v[k])).join(",") + "}";
  return JSON.stringify(v);
}

export function checks(d: Delivery, r?: Result): [string, boolean][] {
  if (!r?.body) return [];
  const actual = r.body;
  return [["HTTP", d.status === r.status], ...Object.entries(d.body).map(([k,v]): [string,boolean] =>
    [k,k === "explanation" ? typeof actual[k] === "string" && !!actual[k].trim() : canonical(v) === canonical(actual[k])])];
}

export async function replay(f: Fixture, id: string, update: (d: Delivery, r: Result) => void) {
  let arrival = 0;
  async function send(d: Delivery) {
    const row: Result = { arrival: ++arrival };
    update(d, row);
    const start = performance.now();
    try {
      const res = await fetch("/decide", {method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...d.event,session_id:id}), signal:AbortSignal.timeout(8000)});
      const body = await res.json();
      update(d, {...row,status:res.status,body,ms:performance.now()-start});
    } catch (e) {
      update(d, {...row,error:String(e),ms:performance.now()-start});
    }
  }
  for (const group of batches(f)) {
    const pending = [];
    for (const d of group) {
      pending.push(send(d));
      if (group.length > 1) await new Promise(resolve => setTimeout(resolve,25));
    }
    await Promise.all(pending);
  }
}
