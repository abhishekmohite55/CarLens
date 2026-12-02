// Stage F5: the run page, part 1 (docs/frontend/13-storyboard.md, Scenes 5–8): find moments, frames, plate, verify.
// Everything on screen is driven by the run's real events; animations loop only while a step really runs (rule 2).
// Users see no Sent / Received (owner, 14 Nov).
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router";
import { api } from "../shared/api";
import { Car3D } from "./Car3D";
import { ConfirmCard, type ConfirmPayload } from "./ConfirmCard";
import { DamageCosts, MarketValues, PriceCard, ReportBody, type Report } from "./Report";
import { Footer } from "./Footer";
import { useSession } from "./session";
import { SPOTS, VIEWS, type Spot } from "./car";
import { Lens } from "./Lens";
import { springs, swap } from "./motion";
import {
  apply, diaryLine, emptyRun, LOCATE_STAGES, LOOKING_FOR, LOOKING_FOR_US, pinsFor, question, spotFor, STEP_NAME, STEPS,
  type Moment, type Run, type RunEvent, type Verdicts,
} from "./runState";
import { money, type Market } from "./market";
import { Logo } from "./MarketTag";
import { durationText } from "./upload";
import {
  allQueries, PriceList, QueryList, SearchRows, Ticker, Typing,
  type Figures, type PlanQueries, type SearchResults, type Trimmed,
} from "./WebSteps";

/** Map raw network/SSL/timeout errors to a user-friendly message. Full text visible in admin console. */
function friendlyError(raw: string | undefined): string {
  if (!raw) return "";
  if (/ssl|certificate|handshake/i.test(raw)) return "Could not reach the AI service. Resume to try again.";
  if (/dns|name.*resolv|no.*address|getaddrinfo/i.test(raw)) return "Network could not reach the AI service. Check DNS. Resume to retry.";
  if (/timeout|timed out|read timeout/i.test(raw)) return "The AI service took too long to respond. Resume to try again.";
  if (/connect(ion)? refused|connection.*reset|broken pipe/i.test(raw)) return "Connection to the AI service was refused. Resume to try again.";
  return raw;
}

/** A run file as JSON, or null when it is missing or the network fails (never rejects). */
async function getJson(path: string): Promise<any> {
  try {
    const response = await fetch(path, { cache: "no-store" });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

/** Rebuilds the run from its events and keeps following them. The stream ends when the run ends (hardening A7):
 * the server sends "end" and the page closes it (not on run_done: an earlier failure before a Resume is in the
 * history too); reopen() (after Resume) asks only for events after the last one it has. */
function useRun(id: string) {
  const [run, setRun] = useState<Run>(emptyRun);
  const [missing, setMissing] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const [online, setOnline] = useState(true);
  const lastSeq = useRef(0);
  const [stream, setStream] = useState(0);
  useEffect(() => {
    lastSeq.current = 0;
    setRun(emptyRun());
  }, [id]);
  useEffect(() => {
    const after = lastSeq.current;
    const source = new EventSource(`/api/runs/${id}/events${after ? `?after=${after}` : ""}`);
    source.onopen = () => setOnline(true);
    source.onmessage = (m) => {
      const e: RunEvent = JSON.parse(m.data);
      if (e.seq <= lastSeq.current) return; // already have it
      lastSeq.current = e.seq;
      setRun((r) => apply(r, e));
    };
    source.addEventListener("end", () => source.close()); // the run's last event is run_done: stop asking
    source.onerror = () => {
      setOnline(false);
      fetch(`/api/runs/${id}`).then((r) => {
        if (r.status === 404) { setMissing(true); source.close(); }
        if (r.status === 401) { setSignedOut(true); source.close(); } // session ended (24 h): sign in, then come back
      }).catch(() => {}); // server unreachable: the browser keeps retrying the stream

    };
    return () => source.close();
  }, [id, stream]);
  return { run, missing, online, signedOut, reopen: () => setStream((n) => n + 1) };
}

/** Counts up once a second; returns m:ss since `since`. */
function useTimer(since?: string, running = true) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  return since ? durationText(Math.max(0, (now - Date.parse(since)) / 1000)) : "0:00";
}

/** A number that steps up every `ms` while `on`. */
function useCycle(ms: number, on: boolean) {
  const [i, setI] = useState(0);
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => setI((n) => n + 1), ms);
    return () => clearInterval(timer);
  }, [ms, on]);
  return i;
}

function viewFor(spot: Spot): number {
  const [x, y] = SPOTS[spot];
  if (y > 0.5) return VIEWS.left;
  if (y < -0.5) return VIEWS.right;
  return x < 0 ? VIEWS.rear : VIEWS.front;
}

/** The plate, its characters arriving left to right, each blurred first and then sharp (Scene 7). */
function Plate({ text }: { text: string }) {
  return (
    <p className="text-title inline-flex rounded-input border-2 border-ink bg-top px-4 py-2 font-semibold tracking-widest" aria-label={text}>
      {[...text].map((c, i) => (
        <motion.span key={i} aria-hidden initial={{ opacity: 0, filter: "blur(6px)" }} animate={{ opacity: 1, filter: "blur(0px)" }}
          transition={{ duration: 0.25, delay: i * 0.08 }}>{c}</motion.span>
      ))}
    </p>
  );
}

/** Frames (Scene 6): thin slivers fan out like a hand of cards, one lifts as the sharpest; it starts again per moment. */
function FrameFan({ turn }: { turn: number }) {
  const angles = [-24, -18, -12, -6, 0, 6, 12, 18, 24];
  const best = turn % angles.length;
  return (
    <div key={turn} className="relative mx-auto mb-4 h-16 w-24" aria-hidden>
      {angles.map((angle, i) => (
        <motion.span key={i} className="absolute bottom-0 left-1/2 h-14 w-3 -ml-1.5 rounded-sm border border-line-strong bg-surface"
          style={{ originY: 1 }} initial={{ rotate: 0, opacity: 0 }}
          animate={{ rotate: angle, opacity: 1, y: i === best ? -10 : 0, scale: i === best ? 1.15 : 1 }}
          transition={{ ...springs.rubber, delay: i * 0.02 }} />
      ))}
    </div>
  );
}

const chip = "text-label rounded-full bg-surface px-4 py-2 shadow-panel";

// Hardening U1: a new run id builds a fresh page, so nothing from the previous run can stay on screen.
export function RunPage() {
  const { id = "" } = useParams();
  return <RunView key={id} id={id} />;
}

function RunView({ id }: { id: string }) {
  const { run, missing, online, signedOut, reopen } = useRun(id);
  const { me, setMe } = useSession();
  // The session ended: forget it here too, or the sign-in page would send us straight back (it thinks we are in).
  useEffect(() => { if (signedOut) setMe(null); }, [signedOut, setMe]);
  const [resumeProblem, setResumeProblem] = useState("");
  const [resuming, setResuming] = useState(false);
  const resume = async () => {
    setResumeProblem("");
    setResuming(true);
    try {
      await api(`/api/runs/${id}/resume`, { method: "POST" });
      reopen(); // the stream closed at run_done: follow the resumed run
    } catch (e) {
      setResumeProblem(e instanceof Error ? e.message : "Could not resume. Try again.");
    } finally {
      setResuming(false);
    }
  };
  const [moments, setMoments] = useState<Moment[]>();
  const [unseen, setUnseen] = useState<string[]>(); // sides the video did not show (locate coverage)
  const [flash, setFlash] = useState<string>(); // damage card picked by tapping its pin
  const [verdicts, setVerdicts] = useState<Verdicts>();
  const s = run.steps;
  const [sentConfirm, setSentConfirm] = useState(false); // confirmed here; the next events are on their way
  // US run (07-us-market.md §13): the run's own market from meta.json; the car, VIN, state and miles from the VIN start.
  const [us, setUs] = useState(false);
  const [runMarket, setRunMarket] = useState<Market>(); // the logo's IN / US tag: this run's market
  const [usFacts, setUsFacts] = useState<string[]>();
  useEffect(() => {
    void getJson(`/api/runs/${id}/files/meta.json`).then((meta) => {
      if (meta) setRunMarket(meta.market === "us" ? "us" : "in");
      if (meta?.market !== "us") return;
      setUs(true);
      void getJson(`/api/runs/${id}/files/04_confirm.json`).then((c) => {
        const car = c?.car ?? {};
        const miles = meta.miles_user ?? c?.miles_user;
        setUsFacts([
          [car.year, car.make, car.model, car.variant].filter(Boolean).join(" ") || undefined,
          meta.vin ? `VIN ${meta.vin}` : undefined,
          meta.state || c?.state || "US-wide",
          miles != null ? `${Number(miles).toLocaleString("en-US")} mi` : undefined,
        ].filter(Boolean) as string[]);
      });
    });
  }, [id]);

  // Moments once locate is done; verdicts once verify is done (read from the run's saved results).
  useEffect(() => {
    if (s.locate.state === "done" && !moments)
      void getJson(`/api/runs/${id}/files/01_locate/response.json`).then((r) => {
        if (!r?.parsed?.items) return;
        setMoments(r.parsed.items);
        const cov = r.parsed.coverage ?? {};
        setUnseen(["front", "rear", "left", "right"].filter((side) => cov[side] === false));
      });
  }, [s.locate.state, id, moments]);
  useEffect(() => {
    if (s.verify.state !== "done" || verdicts) return;
    void getJson(`/api/runs/${id}/files/03_verify/response.json`).then((r) => {
      const p = r?.parsed;
      if (!p) return;
      const findings: { item_id: string; confirmed: boolean }[] = p.findings ?? [];
      const plateIds = p.plate?.source === "ocr" ? (moments ?? []).filter((m) => m.category === "plate").map((m) => m.id) : [];
      const v = p.vehicle ?? {};
      const car = ["make", "model", "variant", "year"].map((k) => v[k]?.value).filter(Boolean).join(" ");
      setVerdicts({
        confirmed: [...findings.filter((f) => f.confirmed).map((f) => f.item_id), ...plateIds],
        rejected: findings.filter((f) => !f.confirmed).map((f) => f.item_id),
        plate: p.plate?.text, km: p.odometer_km?.value ?? undefined, car: car || undefined,
      });
    });
  }, [s.verify.state, id, verdicts, moments]);

  const current = run.current;
  const step = current ? s[current] : undefined;
  const waiting = run.waiting && !sentConfirm;
  const live = !!current && !waiting && !run.ended;
  const timer = useTimer(step?.startedAt, live);
  const lookingFor = useCycle(2600, current === "locate" && /Asking/i.test(step?.progress ?? ""));
  const checkOn = live && (current === "frames" || current === "verify") && !!moments?.length;
  const checkIndex = useCycle(current === "frames" ? 700 : 1900, checkOn);
  const checking = checkOn ? moments![checkIndex % moments!.length] : undefined;
  const view = checking ? viewFor(spotFor(checking)) : waiting || run.ended ? VIEWS.front : undefined;
  const pins = useMemo(() => pinsFor(moments, verdicts), [moments, verdicts]);

  // --- Web steps (F7): read each step's saved result when it is there ---
  const [plan, setPlan] = useState<PlanQueries>();
  const [search, setSearch] = useState<SearchResults>();
  const [trimmed, setTrimmed] = useState<Trimmed>();
  const [figures, setFigures] = useState<Figures>();
  useEffect(() => {
    if (s.plan.state === "done" && !plan) void getJson(`/api/runs/${id}/files/06_plan/queries.json`).then((r) => r && setPlan(r));
  }, [s.plan.state, id, plan]);
  useEffect(() => {
    if (s.search.state === "done" && !search) void getJson(`/api/runs/${id}/files/07_search/results.json`).then((r) => r && setSearch(r));
  }, [s.search.state, id, search]);
  // trimmed.json is saved before the extract model is asked, so the ticker can start while it reads.
  useEffect(() => {
    if ((s.extract.state === "running" && s.extract.progress !== undefined) || s.extract.state === "done")
      if (!trimmed) void getJson(`/api/runs/${id}/files/08_extract/trimmed.json`).then((r) => r && setTrimmed(r));
  }, [s.extract.state, s.extract.progress, id, trimmed]);
  useEffect(() => {
    if (s.extract.state === "done" && !figures) void getJson(`/api/runs/${id}/files/08_extract/figures.json`).then((r) => r && setFigures(r));
  }, [s.extract.state, id, figures]);
  const [report, setReport] = useState<Report>();
  useEffect(() => {
    if (s.report.state === "done" && !report) void getJson(`/api/runs/${id}/files/09_report/report.json`).then((r) => r && setReport(r));
  }, [s.report.state, id, report]);
  const navigate = useNavigate();
  const pricingStarted = !!s.pricing.startedAt || s.pricing.state !== "waiting";
  const queries = plan ? allQueries(plan) : [];
  const searchedSoFar = Number(/^(\d+)\//.exec(s.search.progress ?? "")?.[1] ?? 0);
  const planGoal = useCycle(2200, current === "plan" && live);
  const goals = us ? ["used listings", "the original MSRP", "repair costs", "tire prices"]
    : ["used listings", "today's new price", "repair costs", "tyre prices"];
  const webStep = ["plan", "search", "extract"].includes(current ?? "") || (!!plan && !pricingStarted);
  const extra: Record<string, string> = {};
  if (plan) extra.plan = plan.llm_called ? `Wrote ${queries.length} searches.` : `Wrote ${queries.length} searches. No damage to price, so no AI was needed.`;
  if (search) extra.search = `${search.totals.queries} searches, ${search.totals.results} results from ${search.totals.unique_urls} sites.`;
  extra.pricing = "Price worked out.";
  extra.report = "Report ready.";
  if (figures) extra.extract = `Kept ${figures.kept.length} prices that match their source; dropped ${figures.rejected.length + figures.outliers.length}, each with a reason.`;

  // Report: tapping a pin on the car jumps to its damage card (F10).
  const flashMoment = flash ? moments?.find((m) => m.id === flash) : undefined;
  const pickPin = (index: number) => {
    const m = moments?.[index];
    const card = m && document.getElementById(`damage-${m.id}`);
    if (!m || !card) return;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    setFlash(m.id);
    setTimeout(() => setFlash(undefined), 1800);
  };

  // The tab says what is happening, because people leave it during a run.
  useEffect(() => {
    const lakh = (v: number) => (v / 100000).toFixed(2);
    const usd = report?.price.currency === "USD";
    document.title = report?.price.status === "ok"
      ? usd ? `${money(report.price.low, "USD")}–${money(report.price.high, "USD")} — CarLens`
        : `₹${lakh(report.price.low)}–${lakh(report.price.high)} lakh — CarLens`
      : report ? "Report ready — CarLens"
      : waiting ? "Waiting for you — CarLens"
      : run.ended?.status === "failed" ? `Stopped at ${STEP_NAME[run.ended.failedAt ?? ""] ?? "a step"} — CarLens`
      : current ? `${STEP_NAME[current]} — CarLens` : "CarLens";
    return () => { document.title = "CarLens"; };
  }, [waiting, run.ended, current, report]);

  if (signedOut) return me === null ? <Navigate to={`/sign-in?next=${encodeURIComponent(`/run/${id}`)}`} replace /> : null;
  if (missing)
    return (
      <div className="flex min-h-svh items-center justify-center bg-canvas px-4 text-ink">
        <Lens scene="missing" radius={32} className="w-[min(92vw,24rem)]">
          <div className="space-y-4 p-6">
            <p className="text-heading">This run does not exist.</p>
            <Link to="/home" className="text-label inline-block rounded-full bg-canvas px-5 py-3 text-ink">Go to Home</Link>
          </div>
        </Lens>
      </div>
    );

  // --- The Lens: step pill while running, a still card when the run needs the user or has stopped ---
  let lens;
  const lastDone = [...STEPS].reverse().find((k) => s[k].state === "done");
  if (report) {
    lens = (
      <Lens scene="price" radius={28} className="w-[min(94vw,32rem)]">
        <PriceCard report={report} />
      </Lens>
    );
  } else if (run.ended?.status === "failed") {
    const at = run.ended.failedAt ?? "";
    lens = (
      <Lens scene="failed" radius={32} tone="danger" className="w-[min(92vw,28rem)]">
        <div className="space-y-3 p-6">
          <p className="text-heading">{at === "admin" ? "The owner stopped this run." : `${STEP_NAME[at] ?? "A step"} stopped.`}</p>
          {at !== "admin" && <p className="text-small break-words opacity-90">{friendlyError(run.ended.error ?? s[at]?.error)}</p>}
          <button onClick={resume} disabled={resuming}
            className="text-label rounded-full bg-on-status px-5 py-3 text-danger disabled:opacity-60">
            {resuming ? "Resuming" : at === "admin" ? "Resume" : `Resume from ${STEP_NAME[at]?.toLowerCase() ?? "this step"}`}
          </button>
          <p className="text-small opacity-90">Steps before this one are kept, so resuming is free.</p>
          {resumeProblem && <p role="alert" className="text-small rounded-input bg-on-status/90 px-3 py-2 text-danger">{resumeProblem}{" "}
            {/another run|in progress/i.test(resumeProblem) && <Link to="/home" className="underline">Go to your runs</Link>}</p>}
        </div>
      </Lens>
    );
  } else if (run.ended?.status === "partial") {
    lens = (
      <Lens scene="partial" radius={32} className="w-[min(92vw,28rem)]">
        <div className="space-y-2 p-6">
          <p className="text-heading">This run stopped after {STEP_NAME[lastDone ?? ""]?.toLowerCase() ?? "a step"}.</p>
          <p className="text-body opacity-80">It was set to end there.</p>
        </div>
      </Lens>
    );
  } else if (waiting && run.confirmPayload) {
    lens = (
      <Lens scene="confirm" radius={32} className="w-full">
        <ConfirmCard runId={id} payload={run.confirmPayload as ConfirmPayload} onConfirmed={() => setSentConfirm(true)} />
      </Lens>
    );
  } else if (current === "plan" && live) {
    // The pill stretches into a search bar (Scene 11).
    lens = (
      <Lens scene="plan" radius={22} spring="rubber" className="h-11 w-[min(92vw,30rem)]">
        <div className="text-label flex h-full items-center justify-between gap-4 px-5">
          <Typing text={`Planning searches for ${goals[planGoal % goals.length]}`} />
          <span className="tabular-nums opacity-70">{timer}</span>
        </div>
      </Lens>
    );
  } else {
    lens = (
      <Lens scene={current ?? "connecting"} radius={22} spring="rubber" className="h-11">
        <div className="text-label flex h-full items-center gap-4 px-5 whitespace-nowrap">
          <span>{current && !(current === "confirm" && sentConfirm) ? STEP_NAME[current] : current ? "Details confirmed" : "Connecting"}</span>
          {current && current !== "confirm" && <span className="tabular-nums opacity-70">{timer}</span>}
        </div>
      </Lens>
    );
  }

  // --- The line under the car: what is happening right now, in plain words ---
  let stageLine = "";
  if (current === "upload") stageLine = "Checking the video";
  if (current === "locate") {
    const reached = LOCATE_STAGES.filter(([re]) => re.test(step?.progress ?? "")).pop();
    const looking = us ? LOOKING_FOR_US : LOOKING_FOR;
    stageLine = /Asking/i.test(step?.progress ?? "") ? looking[lookingFor % looking.length] : reached?.[1] ?? "Getting the video ready";
  }
  if (current === "frames") {
    const m = /^(\d+) \/ (\d+)/.exec(step?.progress ?? "");
    stageLine = m ? `Checking frames around each moment, ${m[1]} of ${m[2]}` : "Checking frames around each moment";
  }
  if (current === "verify") stageLine = checking ? question(checking, us) : run.plate && !us ? "Reading the plate" : "Getting the frames ready";
  if (current === "photos") stageLine = "Scoring your photos";
  if (current === "plan") stageLine = "Choosing what to search for";
  if (current === "search") stageLine = queries.length ? `Searching the web, ${searchedSoFar} of ${queries.length}` : "Searching the web";
  if (current === "extract") stageLine = trimmed ? "Reading prices from what the web returned" : "Picking the results that mention a price";
  if (current === "confirm" && sentConfirm) stageLine = "Starting the next step";

  const locateStage = current === "locate" ? LOCATE_STAGES.findIndex(([re]) => re.test(step?.progress ?? "")) : -1;
  const diary = STEPS.filter((k) => s[k].state === "done" || s[k].state === "skipped");

  return (
    <div className="min-h-svh bg-canvas text-ink">
      <header className="flex items-center justify-between gap-3 px-4 pt-4 sm:px-8 sm:pt-6">
        <Logo market={me?.role === "admin" && me.root ? runMarket : undefined /* step 13: tag for the root admin only */} />
        <Link to="/home" className="text-label rounded-full px-4 py-2 text-ink-2 hover:text-ink">My runs</Link>
      </header>

      {/* The Lens stays pinned while the page scrolls. While confirm waits, the Lens is the card on the right instead. */}
      {/* With the report the price card moves down beside the car (demo UI U3). */}
      {!waiting && !report && (
        <div className="sticky top-0 relative z-10 flex min-h-20 justify-center bg-canvas/85 px-4 py-4 backdrop-blur-sm">
          {lens}
          {/* Verify: a drop leaves the pill and hangs below it as the loupe; it merges back when the answer comes (Scene 8). */}
          <AnimatePresence>
            {current === "verify" && live && (
              <motion.span key="loupe" aria-hidden className="absolute bottom-0 left-1/2 h-4 w-4 -translate-x-1/2 rounded-full border-2 border-ink"
                initial={{ y: -22, scale: 0.3, opacity: 0 }} animate={{ y: [6, 12, 6], scale: 1, opacity: 1 }}
                exit={{ y: -22, scale: 0.3, opacity: 0 }}
                transition={{ y: { duration: 2.4, repeat: Infinity, ease: "easeInOut" }, default: springs.rubber }} />
            )}
          </AnimatePresence>
        </div>
      )}
      {!online && !run.ended && (
        <p className="text-small text-center text-warn-text">Connection lost. Reconnecting.</p>
      )}

      <main className={`mx-auto px-4 pb-24 sm:px-8 ${waiting ? "max-w-6xl pt-4 lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(22rem,28rem)] lg:items-start lg:gap-10" : report ? "max-w-6xl" : "max-w-3xl"}`}>
        {/* Confirm: the card sits on the right on wide screens, above the car on phones. No scroll box around it:
            the Lens's shape animation measures wrongly inside one (the card came out stretched and clipped). */}
        {waiting && <aside className="mb-8 min-w-0 lg:order-2 lg:mb-0">{lens}</aside>}
        <div>
        {/* While the web steps run, the car sinks back and dims (Scene 11). */}
        {/* Demo UI U3 (2 Dec): with the report the car glides into a small panel at the top left and the key numbers
            sit beside it, so the report takes the page. */}
        <div className={report ? "mt-6 grid items-center gap-6 lg:grid-cols-[18rem_minmax(0,1fr)] lg:gap-8" : ""}>
          <motion.div layout transition={springs.settle}
            className={`relative ${report ? "h-52 w-full" : `transition-[height,opacity] duration-500 ${webStep ? "h-[clamp(10rem,28vw,15rem)] opacity-40" : "h-[clamp(15rem,48vw,26rem)]"}`}`}>
            <Car3D className="absolute inset-0 h-full w-full" view={view} pins={pins} unseen={unseen}
              checking={checking ? spotFor(checking) : flashMoment ? spotFor(flashMoment) : undefined}
              secondsPerTurn={live ? 24 : 60} onPinClick={report ? pickPin : undefined} />
          </motion.div>
          {report && <div className="flex justify-center lg:justify-start">{lens}</div>}
        </div>
        {report && (
          <div className="mt-8 space-y-6">
            <MarketValues report={report} figures={figures} />
            <DamageCosts report={report} figures={figures} />
          </div>
        )}

        <div className={`text-center ${live ? "min-h-24" : ""}`}>
          {current === "frames" && live && <FrameFan turn={checkIndex} />}
          {current === "locate" && (
            <ol className="mb-4 flex justify-center gap-2" aria-label="Progress of this step">
              {LOCATE_STAGES.map(([, label], i) => (
                <motion.li key={label} title={label} layout transition={springs.rubber}
                  className={`h-1.5 rounded-full ${i < locateStage ? "w-6 bg-ink" : i === locateStage ? "w-10 bg-ink" : "w-6 bg-line-strong"}`} />
              ))}
            </ol>
          )}
          {current === "verify" && run.plate && !us && !verdicts && <div className="mb-4"><Plate text={run.plate} /></div>}
          <AnimatePresence mode="wait" initial={false}>
            {stageLine && !waiting && !run.ended && (
              <motion.p key={stageLine} {...swap} transition={{ duration: 0.2 }} className="text-body-l text-ink-2">{stageLine}</motion.p>
            )}
          </AnimatePresence>
          <AnimatePresence>
            {run.note && live && (
              <motion.p key={run.note} {...swap} className="text-small mx-auto mt-3 max-w-md rounded-input border border-warn-line bg-warn-soft px-4 py-2 text-warn-text">
                That AI model did not answer, so the next one is answering.
              </motion.p>
            )}
          </AnimatePresence>
        </div>

        {/* The web: queries, then their sites, then the prices read from them. */}
        <div className="mt-6 space-y-4">
          {/* Once pricing starts, the web lists fold away into their diary lines (owner, 14 Nov). */}
          {!pricingStarted && (
            <>
              {current === "extract" && live && trimmed && <Ticker trimmed={trimmed} moving />}
              {figures && <PriceList figures={figures} trimmed={trimmed} />}
              {search && !figures && current !== "extract" && <SearchRows search={search} />}
              {plan && !search && <QueryList queries={queries} done={current === "search" ? searchedSoFar : undefined} />}
            </>
          )}
        </div>

        {report && <ReportBody report={report} runId={id} flash={flash} figures={figures} trimmed={trimmed} />}

        {/* The shelf: facts the pipeline has learned (Scene 8). US: the VIN car, state and miles from the start. */}
        {(us ? usFacts : verdicts) && !report && (
          <div className="mt-6 flex flex-wrap justify-center gap-2">
            {(us ? usFacts ?? [] : [verdicts?.car, verdicts?.plate, verdicts?.km !== undefined ? `${verdicts.km.toLocaleString("en-IN")} km` : undefined])
              .filter(Boolean).map((fact, i) => (
                <motion.span key={fact} className={chip} initial={{ opacity: 0, y: -16 }} animate={{ opacity: 1, y: 0 }}
                  transition={{ ...springs.settle, delay: i * 0.12 }}>{fact}</motion.span>
              ))}
          </div>
        )}

        {/* The diary: one line per finished step; it stays as the run moves on. */}
        {diary.length > 0 && !report && ( /* D5: the report replaces the step diary (it repeated the old price line) */
          <ol className="mt-16 space-y-3 border-l border-line pl-5">
            {diary.map((k) => (
              <motion.li key={k} {...swap} className="text-body text-ink-2">
                <span className="text-label mr-2 text-ink">{STEP_NAME[k]}</span>{diaryLine(k, run, moments, verdicts, extra)}
              </motion.li>
            ))}
            {run.resumedAt.map((ts) => (
              <li key={ts} className="text-small text-ink-3">
                Resumed at {new Date(ts).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })} after the step above stopped.
              </li>
            ))}
          </ol>
        )}

        {/* The loop (Scene 16): the price card closes back into the upload pill on Home. */}
        {report && (
          <div className="mt-20 flex flex-col items-center gap-3">
            <button onClick={() => navigate("/home")} className="text-label rounded-full bg-ink px-6 py-3.5 text-canvas shadow-lens">New inspection</button>
          </div>
        )}
        </div>
      </main>
      {report && <Footer />}
    </div>
  );
}
