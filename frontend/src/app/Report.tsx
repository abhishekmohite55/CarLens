// Stage F8: the price card and the report (docs/frontend/13-storyboard.md, Scenes 14–16; contents 02-design.md §5).
// Reads 09_report/report.json, written by the backend's report node (Python only, no AI).
import { motion } from "motion/react";
import type { ReactNode } from "react";
import { springs } from "./motion";
import { RollingNumber } from "./RollingNumber";
import { domainOf, type FigureLabels, type Figures, type Trimmed } from "./WebSteps";
import { money } from "./market";

type Link = { id?: string; url?: string; title?: string } | string;
type Where = { time?: string | null; side?: string | null; frame?: string | null };
/** US runs only (stage U5): the state price next to the US-wide one, or why not. */
type StatePrice = { status: "ok"; name: string; low: number; high: number; listings: number } | { status: "unavailable"; name?: string; reason?: string };
/** D5 (owner 2 Dec): the dealer offer's market values and repair deductions, worked out by the backend (pricing_us). */
type ValueRow = { value: number; price: number; miles_adjust?: number; trim?: string | null; miles?: number | null;
  condition?: string | null; url?: string | null };
type ValueKind = { n: number; low: number; high: number; median: number; rows: ValueRow[] };
type CostRow = { text: string; work?: string | null; mid: number; top: number; url?: string | null };
type PartCost = { for: string; issue?: string; severity?: string; action?: string; repair: number | null; repair_high: number | null;
  replace: number | null; replace_high: number | null; repair_prices: CostRow[]; replace_prices: CostRow[] };
type Offer = { gap?: number; min_source?: string; min_ratio?: number; max_source?: string; condition?: string;
  values?: Partial<Record<"trade_in" | "private_party" | "dealer_retail" | "average" | "listings" | "msrp", ValueKind>>;
  deductions?: { items: PartCost[]; repair_total: number; repair_high_total: number; unpriced: string[] } };
type PriceUs = { currency?: string; scope?: string; state?: StatePrice } & Offer;
export type Report = {
  vehicle: { make?: string; model?: string; variant?: string; year?: number; fuel?: string; plate?: string; city?: string;
    state?: string; odometer_km?: number; km_from?: string; plate_from?: string; changed?: string[];
    vin?: string; state_code?: string; miles_used?: number; miles_source?: string };
  price: ({ status: "ok"; low: number; high: number; new_price?: { value: number; sources: Link[] };
    listings_used?: { year: number; price: number; source: Link }[]; how?: string[] } | { status: "unavailable"; reason: string }) & PriceUs;
  us?: {
    miles: { text: string };
    vin_match: { result?: string; confidence?: number; reason?: string; action?: string } | null;
    vehicle_details: { available: boolean; lines: string[]; recalls: { campaign?: string; component?: string; summary?: string }[] };
  };
  condition_summary: string[];
  damage: ({ item_id: string; part?: string; issue?: string; severity?: string; action?: string; description?: string } & Where)[];
  tyres: ({ position?: string; tyre_score?: number | null; tread?: string | null; from: string; tier?: string; description?: string } & Where)[];
  repairs: { items: { for: string; cost: number; up_to?: number; note?: string; sources: Link[] }[]; total: number; cost_unavailable: string[] };
  coverage: { sides_seen: string[]; sides_not_seen: string[]; tyres_not_seen: string[]; odometer?: string; plate?: string;
    skipped: string[]; not_confirmed: { item_id?: string; label?: string; reason?: string }[] };
};

export const inr = (v: number) => `₹${Math.round(v).toLocaleString("en-IN")}`;
/** The run's currency (US runs: $), never the visitor's. */
const fmtFor = (report: Report) => (v: number) => money(v, report.price.currency);
const words = (s?: string | null) => (s ?? "").replace(/_/g, " ");
export const carName = (v: Report["vehicle"]) => [v.make, v.model, v.variant, v.year].filter(Boolean).join(" ");

function SourceLink({ link }: { link: Link }) {
  const url = typeof link === "string" ? undefined : link.url;
  if (!url) return <span className="text-small text-ink-3">{typeof link === "string" ? link : link.id}</span>;
  return <a href={url} target="_blank" rel="noreferrer" className="text-small text-ink-2 underline decoration-line-strong underline-offset-4 hover:text-ink">{domainOf(url)}</a>;
}

/** The price card: the Lens at its largest. Digits roll in. No working shown (owner, 14 Nov). */
export function PriceCard({ report }: { report: Report }) {
  const p = report.price;
  const fmt = fmtFor(report);
  const us = p.currency === "USD";
  const st = p.state;
  const offer = p.scope === "dealer offer";  // D5: the US price is the dealer offer
  const st8 = report.vehicle.state || report.vehicle.state_code;
  // Round 2 points 8, 9: the offer is US-wide; the state is where the car is; the miles with where they came from
  const milesText = report.us?.miles.text ?? (report.vehicle.miles_used != null ? `${report.vehicle.miles_used.toLocaleString("en-US")} mi` : null);
  const place = (offer ? ["US-wide offer", st8 ? `car in ${st8}` : null, milesText]
    : [st8, report.vehicle.miles_used != null ? `${report.vehicle.miles_used.toLocaleString("en-US")} mi` : null]).filter(Boolean).join(" · ");
  const ded = p.deductions;
  const minV = p.min_source ? p.values?.[p.min_source as keyof NonNullable<Offer["values"]>] : undefined;
  const maxV = p.max_source ? p.values?.[p.max_source as keyof NonNullable<Offer["values"]>] : undefined;
  return (
    <div className="space-y-3 p-5 sm:p-6">
      {/* Demo UI U5 (2 Dec): smaller; VIN top right, state and miles in the card; no source counts (owner). */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-small opacity-75">{carName(report.vehicle)}{report.vehicle.fuel ? `, ${report.vehicle.fuel}` : ""}</p>
          {us && place && <p className="text-small opacity-75">{place}</p>}
        </div>
        {report.vehicle.vin && <p className="text-small shrink-0 font-mono opacity-75">{report.vehicle.vin}</p>}
      </div>
      {p.status === "ok" ? (
        <>
          <p className="text-heading tabular"><RollingNumber text={`${fmt(p.low)} to ${fmt(p.high)}`} /></p>
          {offer && ded && minV ? (
            // Round 2 point 1: how the offer was worked out, every number (rounded to $100 above)
            <div className="text-small space-y-0.5 tabular-nums opacity-85">
              <p>Low: {KIND_WORD[p.min_source ?? ""]} median {fmt(minV.median)}{p.min_ratio && p.min_ratio < 1 ? ` × ${p.min_ratio}` : ""}
                {" "}− repairs {fmt(ded.repair_total)}</p>
              <p>High: {maxV ? <>{KIND_WORD[p.max_source ?? ""]} median {fmt(maxV.median)} − highest repairs {fmt(ded.repair_high_total)}</>
                : <>low + {fmt(p.gap ?? 0)} (no higher value was above that)</>}</p>
            </div>
          ) : (
            <p className="text-small opacity-80">{us ? "US-wide fair value after repairs" : "Fair value after repairs"}</p>
          )}
          {us && st && !offer && (
            <p className="text-body rounded-input bg-canvas/60 px-4 py-3">
              {st.status === "ok"
                ? <><b>{st.name}:</b> <span className="tabular-nums">{fmt(st.low)} to {fmt(st.high)}</span></>
                : <><b>{st.name ?? "Your state"}:</b> {st.reason ?? "not enough listings in the state"}.</>}
            </p>
          )}
        </>
      ) : (
        <>
          <p className="text-title">{offer ? "Offer unavailable" : "Valuation unavailable"}</p>
          <p className="text-body opacity-85">{p.reason}</p>
          <p className="text-small opacity-70">Everything else in the report is complete.</p>
        </>
      )}
    </div>
  );
}

const KIND_WORD: Record<string, string> = { trade_in: "trade-in", private_party: "private party", dealer_retail: "dealer retail",
  listings: "listings", average: "average price", msrp: "MSRP" };

/** A figure's amounts: the extract's parsed ones, else read from its price text ("$1,200", "500", "$25k"). */
function amounts(f: FigureLabels & { price_text: string[] }): number[] {
  if (f.inr?.length) return f.inr;
  return f.price_text.map((t) => {
    const m = /(\d[\d,]*(?:\.\d+)?)\s*(k\b)?/i.exec(t);
    return m ? Number(m[1].replace(/,/g, "")) * (m[2] ? 1000 : 1) : NaN;
  }).filter((n) => !Number.isNaN(n));
}
const midOf = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;
const median = (xs: number[]) => {
  const v = [...xs].sort((a, b) => a - b);
  return v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
};

const MARKET: [string, (f: FigureLabels) => boolean][] = [
  ["Trade-in", (f) => f.group === "listing" && f.type === "trade_in"],
  ["Private party", (f) => f.group === "listing" && f.type === "private_party"],
  ["Dealer retail", (f) => f.group === "listing" && f.type === "dealer_retail"],
  ["Listings", (f) => f.group === "listing" && f.type === "single_listing"],
  ["Average price", (f) => f.group === "listing" && f.type === "average"],
  ["MSRP", (f) => f.group === "new_price" && f.type === "msrp"],
];

/** Demo UI U5 (2 Dec): every market value the run found for the car's own year, by kind; click a kind for each value
 *  and its site. Read from the run's saved extract (08_extract/figures.json). */
const KIND_LABEL: [keyof NonNullable<Offer["values"]>, string][] = [["trade_in", "Trade-in"], ["private_party", "Private party"],
  ["dealer_retail", "Dealer retail"], ["listings", "Listings"], ["average", "Average price"], ["msrp", "MSRP"]];

export function MarketValues({ report, figures }: { report: Report; figures?: Figures }) {
  const fmt = fmtFor(report);
  const server = report.price.values;
  if (server) {  // D5: the offer's own values (same year, exact trim first, condition, miles-moved), so the page matches it
    return (
      <div className="space-y-2">
      <p className="text-small text-ink-3">
        Values of the car's year{report.price.condition ? `; guide values for condition: ${report.price.condition}` : ""}; moved to the car's miles. Click a box for each value.
      </p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {KIND_LABEL.map(([kind, label]) => {
          const v = server[kind];
          const used = report.price.min_source === kind || report.price.max_source === kind;
          return (
            <details key={kind} className={`${card} group px-4 py-3 ${used ? "ring-1 ring-ink" : ""}`}>
              <summary className="cursor-pointer list-none">
                <span className="text-small block text-ink-3">{label}{v ? ` (${v.n})` : ""}{used ? " · used" : ""}</span>
                <span className="text-label tabular-nums">{v ? (v.low === v.high ? fmt(v.low) : `${fmt(v.low)} – ${fmt(v.high)}`) : "not found"}</span>
                {v && v.n > 1 && <span className="text-small block tabular-nums text-ink-3">median {fmt(v.median)}</span>}
              </summary>
              {v && (
                <ul className="mt-2 space-y-1 border-t border-line pt-2">
                  {v.rows.map((r, i) => (
                    <li key={i} className="text-small flex items-baseline justify-between gap-3">
                      <span className="tabular-nums">{fmt(r.value)}<span className="ml-2 text-ink-3">
                        {[r.trim, r.condition && words(r.condition), r.miles != null ? `${r.miles.toLocaleString("en-US")} mi` : null,
                          r.miles_adjust ? `${fmt(r.price)} on the site, ${r.miles_adjust > 0 ? "+" : "−"}${fmt(Math.abs(r.miles_adjust))} for miles` : null]
                          .filter(Boolean).join(", ")}</span></span>
                      {r.url && <SourceLink link={{ url: r.url }} />}
                    </li>
                  ))}
                </ul>
              )}
            </details>
          );
        })}
      </div>
      </div>
    );
  }
  const year = String(report.vehicle.year ?? "");
  const seen = new Set<string>();
  const kept = (figures?.kept ?? []).filter((f) => String(f.year ?? "") === year).map((f) => ({ ...f, value: midOf(amounts(f)) }))
    .filter((f) => !Number.isNaN(f.value) && !seen.has(`${f.type}|${Math.round(f.value)}|${f.url}`) && seen.add(`${f.type}|${Math.round(f.value)}|${f.url}`));
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {MARKET.map(([label, test]) => {
        let rows = kept.filter(test);
        if (label === "MSRP" && rows.some((f) => f.match === "exact")) rows = rows.filter((f) => f.match === "exact");
        rows.sort((a, b) => a.value - b.value);
        const lo = rows[0]?.value, hi = rows[rows.length - 1]?.value;
        return (
          <details key={label} className={`${card} group px-4 py-3`}>
            <summary className="cursor-pointer list-none">
              <span className="text-small block text-ink-3">{label}{rows.length ? ` (${rows.length})` : ""}</span>
              <span className="text-label tabular-nums">{rows.length ? (lo === hi ? fmt(lo) : `${fmt(lo)} – ${fmt(hi)}`) : "not found"}</span>
            </summary>
            {rows.length > 0 && (
              <ul className="mt-2 space-y-1 border-t border-line pt-2">
                {rows.map((f, i) => (
                  <li key={i} className="text-small flex items-baseline justify-between gap-3">
                    <span className="tabular-nums">{fmt(f.value)}<span className="ml-2 text-ink-3">
                      {[f.trim || f.variant, f.miles != null ? `${f.miles.toLocaleString("en-US")} mi` : null].filter(Boolean).join(", ")}</span></span>
                    {f.url && <SourceLink link={{ url: f.url }} />}
                  </li>
                ))}
              </ul>
            )}
          </details>
        );
      })}
    </div>
  );
}

const REPAIR_TYPES = ["repair_total", "labour"];
const REPLACE_WORK = ["new_part", "used_part"];
const OFF_MATCH = ["other_part", "other_position", "not_a_price"];

/** Demo UI U5 (2 Dec): each damage with its repair (median of the repair prices found) and replace (highest replacement
 *  price found). D5: from the dealer offer when the run has one, else worked out here from the saved extract. */
type PriceRow = { text: string; value: number; work?: string; url?: string };
const LIGHT_WORK = ["buffing", "touch_up", "scratch_repair", "dent_repair", "repaint", "chip_repair", "full_repair_job", "labour"];

function costsFor(figures?: Figures, trimmed?: Trimmed, report?: Report) {
  const server = report?.price.deductions?.items;
  if (server) {  // D5: the offer's own per-part costs
    const toRows = (rows: CostRow[]) => rows.map((r) => ({ text: r.text, value: r.mid, work: r.work ?? undefined, url: r.url ?? undefined }));
    return (part?: string) => {
      const c = server.find((x) => words(x.for) === words(part));
      return { repair: c?.repair ?? undefined, repairHigh: c?.repair_high ?? undefined, replace: c?.replace_high ?? undefined,
        repairRows: toRows(c?.repair_prices ?? []), replaceRows: toRows(c?.replace_prices ?? []) };
    };
  }
  const all = [...(figures?.kept ?? []), ...(figures?.rejected ?? [])];
  const row = (f: FigureLabels & { source: string; price_text: string[] }, value: number): PriceRow =>
    ({ text: f.price_text.join(" – "), value, work: f.work, url: f.url ?? trimmed?.sources?.[f.source]?.url });
  return (part?: string) => {
    const rows = all.filter((f) => words(f.group) === words(part) && !OFF_MATCH.includes(f.match ?? ""));
    const seen = new Set<string>();  // the same price copied twice counts once
    const once = rows.filter((f) => { const k = `${f.source}|${f.price_text.join("|")}`; return !seen.has(k) && !!seen.add(k); });
    const repairRows = once.filter((f) => !REPLACE_WORK.includes(f.work ?? "") && (REPAIR_TYPES.includes(f.type ?? "") || LIGHT_WORK.includes(f.work ?? "")))
      .map((f) => row(f, midOf(amounts(f)))).filter((r) => !Number.isNaN(r.value)).sort((x, y) => x.value - y.value);
    const replaceRows = once.filter((f) => REPLACE_WORK.includes(f.work ?? "") || (!f.work && f.type === "part_price"))
      .map((f) => row(f, Math.max(...amounts(f)))).filter((r) => Number.isFinite(r.value)).sort((x, y) => x.value - y.value);
    return {
      repair: repairRows.length ? median(repairRows.map((r) => r.value)) : undefined,
      repairHigh: undefined as number | undefined,  // the high end exists only with a dealer offer
      replace: replaceRows.length ? replaceRows[replaceRows.length - 1].value : undefined,
      repairRows, replaceRows,
    };
  };
}

/** Demo UI U5 (2 Dec): every repair and replacement price found for one damage, with its site. */
function PriceRows({ title, rows }: { title: string; rows: PriceRow[] }) {
  return (
    <div>
      <p className="text-small text-ink-3">{title} ({rows.length})</p>
      {rows.length === 0 ? <p className="text-small mt-1 text-ink-3">None found.</p> : (
        <ul className="mt-1 space-y-1">
          {rows.map((r, i) => (
            <li key={i} className="text-small flex items-baseline justify-between gap-3">
              <span><span className="tabular-nums text-ink">{r.text}</span>{r.work && <span className="ml-2 text-ink-3">{words(r.work)}</span>}</span>
              {r.url && <SourceLink link={{ url: r.url }} />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function DamageCosts({ report, figures }: { report: Report; figures?: Figures }) {
  const fmt = fmtFor(report);
  const costs = costsFor(figures, undefined, report);
  const ded = report.price.deductions;
  const cols = "grid-cols-[minmax(0,1fr)_6.5rem_6.5rem_6.5rem]";
  if (report.damage.length === 0 && report.repairs.items.length === 0)
    return <p className="text-body text-ink-3">No damage was confirmed in the video.</p>;
  return (
    <div className={`${card} divide-y divide-line`}>
      <div className={`text-small grid ${cols} gap-3 bg-deep/50 px-5 py-2 text-ink-3`}>
        <span>Damage found</span><span className="text-right">Repair (low end)</span><span className="text-right">Repair (high end)</span>
        <span className="text-right">Replace</span>
      </div>
      {report.damage.map((d) => {
        const c = costs(d.part);
        return (
          <div key={d.item_id} className={`grid ${cols} items-baseline gap-3 px-5 py-3`}>
            <span className="text-body first-letter:uppercase">{[words(d.part), words(d.issue), d.severity].filter(Boolean).join(", ")}</span>
            <span className="text-body text-right tabular-nums">{c.repair != null ? fmt(c.repair) : "—"}</span>
            <span className="text-body text-right tabular-nums">{c.repairHigh != null ? fmt(c.repairHigh) : "—"}</span>
            <span className="text-body text-right tabular-nums">{c.replace != null ? fmt(c.replace) : "—"}</span>
          </div>
        );
      })}
      {/* Round 2 point 6: tires and fixed amounts too, so the rows add up to the totals */}
      {report.repairs.items.filter((r) => !report.damage.some((d) => words(d.part) === words(r.for))).map((r) => (
        <div key={r.for} className={`grid ${cols} items-baseline gap-3 px-5 py-3`}>
          <span className="text-body first-letter:uppercase">{words(r.for)}</span>
          <span className="text-body text-right tabular-nums">{fmt(r.cost)}</span>
          <span className="text-body text-right tabular-nums">{fmt(r.cost)}</span>
          <span className="text-body text-right tabular-nums">—</span>
        </div>
      ))}
      {ded && report.damage.length + report.repairs.items.length > 1 && (  // one row: the total would repeat it
        <div className={`grid ${cols} items-baseline gap-3 px-5 py-3`}>
          <span className="text-label">Total repairs subtracted</span>
          <span className="text-label text-right tabular-nums">{fmt(ded.repair_total)}</span>
          <span className="text-label text-right tabular-nums">{fmt(ded.repair_high_total)}</span>
          <span />
        </div>
      )}
    </div>
  );
}

const TIRE_SPOTS = ["front_left", "front_right", "rear_left", "rear_right"];

/** Owner 2 Dec: all four tires, laid out like the car: the score and tread verify read, "tread not clear in the video"
 *  when verify saw the tire but could not judge it (its own words below), "not visible in the video" when never seen. */
function UsTires({ report }: { report: Report }) {
  const fmt = fmtFor(report);
  const key = (s?: string | null) => (s ?? "").toLowerCase().replace(/[\s-]+/g, "_");
  return (
    <div className="grid grid-cols-2 gap-4">
      {TIRE_SPOTS.map((spot) => {
        const t = report.tyres.find((x) => key(x.position) === spot);
        const cost = report.repairs.items.find((r) => key(r.for).startsWith(spot));
        return (
          <article key={spot} className={`${card} space-y-1 px-4 py-3`}>
            <p className="text-label first-letter:uppercase">{words(spot)} tire{t?.from === "photo" ? " (your photo)" : ""}</p>
            {!t ? <p className="text-body text-ink-3">Not visible in the video</p>
              : t.tyre_score != null ? <p className="text-body tabular-nums">{t.tyre_score} of 10{t.tread ? `, ${t.tread}` : ""}</p>
              : <p className="text-body text-ink-2">Tread not clear in the video</p>}
            {t?.description && <p className="text-small text-ink-3">{t.description}</p>}
            {cost && <p className="text-small tabular-nums">Taken off: {fmt(cost.cost)}{cost.note ? ` (${words(cost.note).replace("(config)", "(fixed amount)")})` : ""}</p>}
          </article>
        );
      })}
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <motion.section initial={{ opacity: 0, y: 16 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-60px" }}
      transition={springs.settle} className="mt-16">
      <h2 className="text-heading">{title}</h2>
      <div className="mt-5">{children}</div>
    </motion.section>
  );
}

const card = "rounded-panel bg-surface shadow-panel";

export function ReportBody({ report, runId, flash, figures, trimmed }: { report: Report; runId: string; flash?: string; figures?: Figures; trimmed?: Trimmed }) {
  const v = report.vehicle;
  const fmt = fmtFor(report);
  const usPart = report.us;
  const us = report.price.currency === "USD";
  const tyre = us ? "tire" : "tyre";
  const file = (path: string) => `/api/runs/${runId}/files/${path}`;
  const facts: [string, ReactNode][] = us
    ? [["Miles", usPart?.miles.text ?? "—"]]  // D5: car, fuel, VIN, state are on the price card
    : [
    ["Car", carName(v) || "—"], ["Fuel", v.fuel || "—"],
    ["Plate", v.plate ? `${v.plate}${v.plate_from ? `, ${words(v.plate_from)}` : ""}` : "not read"],
    ["City", v.city ? `${v.city}${v.state ? `, ${v.state}` : ""}` : "—"],
    ["Odometer", v.odometer_km != null ? `${v.odometer_km.toLocaleString("en-IN")} km${v.km_from ? `, ${words(v.km_from)}` : ""}` : "not read"],
  ];
  const match = usPart?.vin_match;
  const c = report.coverage;
  const notChecked = [
    ...c.sides_not_seen.map((s) => `${words(s)} side was not in the video.`),
    ...c.tyres_not_seen.map((t) => `${words(t)} ${tyre} was not seen.`),
    ...c.not_confirmed.map((n) => `${n.label ?? n.item_id}: spotted but not confirmed${n.reason ? ` (${n.reason})` : ""}.`),
    ...c.skipped.map((s) => `${words(s)} was skipped.`),
  ];
  const p = report.price;
  const costOf = costsFor(figures, trimmed, report);  // the same repair / replace numbers as the Damage found list (U5)
  const ded = p.deductions;

  const secYourCar = (
    <>
      <Section title="Your car">
        <dl className={`${card} grid gap-x-8 gap-y-3 px-5 py-4 sm:grid-cols-2`}>
          {facts.map(([k, val]) => (
            <div key={k} className="flex justify-between gap-4 sm:block">
              <dt className="text-small text-ink-3">{k}</dt>
              <dd className="text-body">{val}</dd>
            </div>
          ))}
        </dl>
        {!!v.changed?.length && <p className="text-small mt-3 text-ink-3">Edited by you: {v.changed.map(words).join(", ")}.</p>}
        {us && <p className="text-small mt-3 text-ink-3">The car comes from its VIN.</p>}
        {match?.action === "warn" && (
          <p role="alert" className="text-body mt-3 rounded-input border border-warn-line bg-warn-soft px-4 py-3 text-warn-text">
            The video may not show the car of this VIN{match.reason ? ` (${match.reason})` : ""}. Check the VIN and the video.
          </p>
        )}
        {match?.result === "unsure" && match.action !== "warn" && (
          <p className="text-small mt-3 text-ink-3">The car in the video could not be matched to the VIN: not enough of it was seen.</p>
        )}
      </Section>
    </>
  );
  const secRecalls = (
    <>
      {us && usPart && (
        <Section title="Recalls and safety">
          {!usPart.vehicle_details.available ? <p className="text-body text-ink-3">Recall and safety data were not available for this VIN.</p> : (
            <div className="space-y-4">
              <ul className={`${card} text-body divide-y divide-line`}>
                {usPart.vehicle_details.lines.map((l, i) => <li key={i} className="px-5 py-3">{l}</li>)}
              </ul>
              {usPart.vehicle_details.recalls.length > 0 && (
                <div className={`${card} divide-y divide-line`}>
                  <p className="text-small bg-deep/50 px-5 py-2 text-ink-3">Recalls for this model and year</p>
                  {usPart.vehicle_details.recalls.map((r, i) => (
                    <div key={i} className="space-y-1 px-5 py-3">
                      <p className="text-label">{r.component || "Recall"}{r.campaign ? <span className="text-small ml-2 text-ink-3">{r.campaign}</span> : null}</p>
                      {r.summary && <p className="text-small text-ink-2">{r.summary}</p>}
                    </div>
                  ))}
                </div>
              )}
              <p className="text-small text-ink-3">From NHTSA and EPA data for the VIN. Ask a dealer whether open recalls were done on this car.</p>
            </div>
          )}
        </Section>
      )}
    </>
  );
  const secCondition = (
    <>
      {report.condition_summary.length > 0 && (
        <Section title="Condition">
          <div className="text-body-l max-w-2xl space-y-2 text-ink-2">{report.condition_summary.map((s, i) => <p key={i}>{s}</p>)}</div>
        </Section>
      )}
    </>
  );
  const secDamageSeen = (
    <>
      <Section title={us ? "Where the damage was seen" : "Damage found"}>
        {report.damage.length === 0 ? <p className="text-body text-ink-3">No damage was confirmed in the video.</p> : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {report.damage.map((d) => (
              <article key={d.item_id} id={`damage-${d.item_id}`}
                className={`${card} scroll-mt-24 overflow-hidden transition-shadow duration-500 ${flash === d.item_id ? "ring-2 ring-ink" : ""}`}>
                {d.frame && <img src={file(d.frame)} alt={`${words(d.part)}, ${words(d.issue)}`} loading="lazy" className="aspect-video w-full object-cover" />}
                <div className="space-y-1 px-5 py-4">
                  <p className="text-label">{[words(d.part), words(d.issue), d.severity, d.action !== "none" ? d.action : ""].filter(Boolean).join(", ")}</p>
                  {d.description && <p className="text-body text-ink-2">{d.description}</p>}
                  {d.time && <p className="text-small text-ink-3">At {d.time} in your video</p>}
                </div>
              </article>
            ))}
          </div>
        )}
      </Section>
    </>
  );
  const secTires = (
    <>
      <Section title={us ? "Tires" : "Tyres"}>
        {us ? <UsTires report={report} /> : report.tyres.length === 0 ? <p className="text-body text-ink-3">Tyres were not assessed.</p> : (
          // Laid out like the car: front pair above the rear pair.
          <div className="grid grid-cols-2 gap-4">
            {[...report.tyres].sort((a, b) => (a.position ?? "").localeCompare(b.position ?? "")).map((t, i) => (
              <article key={`${t.position}-${i}`} className={`${card} overflow-hidden`}>
                <div className="space-y-1 px-4 py-3">
                  <p className="text-label">{words(t.position) || (us ? "Tire" : "Tyre")}{t.from === "photo" ? " (your photo)" : ""}</p>
                  <p className="text-body tabular-nums">{t.tyre_score != null ? `${t.tyre_score} of 10` : "Score unclear"}{t.tread ? `, ${t.tread}` : ""}</p>
                  {t.tier && <p className="text-small text-ink-3">{words(t.tier)}</p>}
                </div>
              </article>
            ))}
          </div>
        )}
      </Section>
    </>
  );
  const secRepairCosts = (
    <>
      <Section title="Repair costs">
        {/* Demo UI U5 (2 Dec): per damage, the repair (median) and replace (highest) numbers and every price behind them. */}
        <div className="space-y-4">
          {report.damage.map((d) => {
            const c = costOf(d.part);
            return (
              <article key={d.item_id} className={`${card} space-y-4 px-5 py-4`}>
                <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                  <p className="text-label first-letter:uppercase">{[words(d.part), words(d.issue), d.severity].filter(Boolean).join(", ")}</p>
                  <p className="text-body tabular-nums">
                    Repair {c.repair != null ? fmt(c.repair) : "—"}{c.repairHigh != null && c.repairHigh !== c.repair ? ` – ${fmt(c.repairHigh)}` : ""}
                    <span className="mx-2 text-ink-3">·</span>Replace {c.replace != null ? fmt(c.replace) : "—"}
                  </p>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <PriceRows title="Repair prices found" rows={c.repairRows} />
                  <PriceRows title="Replacement prices found" rows={c.replaceRows} />
                </div>
              </article>
            );
          })}
          {report.repairs.items.filter((r) => !report.damage.some((d) => words(d.part) === words(r.for))).map((r) => (
            <div key={r.for} className={`${card} flex justify-between gap-4 px-5 py-3`}>
              <span className="text-body first-letter:uppercase">{words(r.for)}{r.note ? <span className="text-small ml-2 text-ink-3">{words(r.note).replace("(config)", "(fixed amount)")}</span> : null}</span>
              <span className="text-body tabular-nums">{fmt(r.cost)}</span>
            </div>
          ))}
          {report.damage.length === 0 && report.repairs.items.length === 0 && <p className="text-body text-ink-3">Nothing to repair was priced.</p>}
        </div>
        <p className="text-small mt-3 text-ink-3">
          Repair = the middle of the repair prices found; replace = the highest replacement price found.
          {ded ? <> Taken off the offer: <span className="tabular-nums">{fmt(ded.repair_total)}</span> at the low end (middle repair prices),{" "}
            <span className="tabular-nums">{fmt(ded.repair_high_total)}</span> at the high end (highest repair prices).</>
            : <> Taken off the price: <span className="tabular-nums">{fmt(report.repairs.total)}</span>.</>}
        </p>
      </Section>
    </>
  );
  const secWherePrices = (
    <>
      {p.status === "ok" && p.new_price && p.listings_used && (
        <Section title="Where the prices came from">
          <div className={`${card} max-w-2xl divide-y divide-line`}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-5 py-3">
              <span className="text-body"><span className="text-label mr-2">{us ? "Original MSRP" : "New car today"}</span><span className="tabular-nums">{fmt(p.new_price.value)}</span></span>
              <span className="flex flex-wrap gap-3">{p.new_price.sources.map((s, i) => <SourceLink key={i} link={s} />)}</span>
            </div>
            <p className="text-small bg-deep/50 px-5 py-2 text-ink-3">Used listings compared ({p.listings_used.length})</p>
            {p.listings_used.map((l, i) => (
              <div key={i} className="flex items-baseline justify-between gap-4 px-5 py-2.5">
                <span className="text-body tabular-nums">{l.year}, {fmt(l.price)}</span><SourceLink link={l.source} />
              </div>
            ))}
          </div>
        </Section>
      )}
    </>
  );
  const secNotChecked = (
    <>
      <Section title="Not checked">
        {notChecked.length === 0 ? <p className="text-body text-ink-3">Every side, {tyre} and reading was covered.</p> : (
          <ul className="text-body max-w-2xl list-disc space-y-1.5 pl-5 text-ink-2">
            {notChecked.map((n, i) => <li key={i} className="first-letter:uppercase">{n}</li>)}
          </ul>
        )}
      </Section>
    </>
  );
  const secVinNotes = (
    <>
      {(match?.action === "warn" || match?.result === "unsure") && (
        <div className="mt-10">
          {match?.action === "warn" ? (
            <p role="alert" className="text-body rounded-input border border-warn-line bg-warn-soft px-4 py-3 text-warn-text">
              The video may not show the car of this VIN{match.reason ? ` (${match.reason})` : ""}. Check the VIN and the video.
            </p>
          ) : <p className="text-small text-ink-3">The car in the video could not be matched to the VIN: not enough of it was seen.</p>}
        </div>
      )}
    </>
  );
  // Round 2 point 7 (owner 2 Dec): US reads like a dealer sheet — the money first (the offer, values and damage list
  // are above this), then where the damage was seen, the repair prices, tires, condition, recalls. India: as before.
  return (
    <div>
      {us ? <>{secVinNotes}{secDamageSeen}{secRepairCosts}{secTires}{secCondition}{secRecalls}{secWherePrices}{secNotChecked}</>
        : <>{secYourCar}{secCondition}{secDamageSeen}{secTires}{secRepairCosts}{secWherePrices}{secNotChecked}</>}
    </div>
  );
}
