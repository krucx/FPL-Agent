// What the agent recommended, what the owner approved and what the FPL team did.
type Kind = "captain" | "vice_captain" | "transfers" | "chip" | "starting_xi";
interface Choices { captain: string | null; vice_captain: string | null; transfers: string[]; chip: string | null; starting_xi: string[] | null }
export interface DecisionDoc {
  plan_status: "applied" | "approved_not_applied" | "not_approved" | "no_plan";
  compared_with: "approved" | "recommended" | null;
  recommended: Choices | null;
  approved: Choices | null;
  actual: Choices;
  changed: { approved: Kind[]; actual: Kind[] };
}

const STATUS: Record<DecisionDoc["plan_status"], string> = {
  applied: "The approved Plan was applied: FPL's read-back matched it.",
  approved_not_applied: "The Plan was approved but Apply was never verified.",
  not_approved: "The Plan was never approved or applied.",
  no_plan: "No Plan was saved for this Gameweek.",
};
const ROWS: [Kind, string][] = [["captain", "Captain"], ["vice_captain", "Vice-captain"], ["transfers", "Transfers"], ["chip", "Chip"], ["starting_xi", "Starting XI"]];

// The XI is long: after the recommendation, show only who came in and went out.
function value(kind: Kind, choices: Choices, against: Choices | null): string {
  if (kind === "transfers") return choices.transfers.join(", ") || "None";
  if (kind !== "starting_xi") return choices[kind] ?? "None";
  const xi = choices.starting_xi;
  if (!xi) return "Not recorded";
  const base = against?.starting_xi;
  if (!base) return xi.join(", ");
  const came = xi.filter((name) => !base.includes(name));
  const went = base.filter((name) => !xi.includes(name));
  return came.length ? `In: ${came.join(", ")} · Out: ${went.join(", ")}` : "Same eleven";
}

export function Decisions({ decisions }: { decisions: DecisionDoc }) {
  const { recommended, approved, actual, changed } = decisions;
  const reference = decisions.compared_with === "approved" ? approved : recommended;
  const differs = decisions.compared_with === "approved" ? "Differs from the approved Plan" : "Differs from the recommendation";
  return <>
    <p>{STATUS[decisions.plan_status]}</p>
    {ROWS.map(([kind, label]) => <div className="choice" role="group" aria-label={`${label} choice`} key={kind}>
      <h4>{label}</h4>
      <dl>
        {recommended && <div><dt>Agent recommended</dt><dd>{value(kind, recommended, null)}</dd></div>}
        {approved && <div><dt>You approved</dt><dd>{value(kind, approved, recommended)}{changed.approved.includes(kind) && <span className="choice-changed">Changed from the recommendation</span>}</dd></div>}
        <div><dt>Your FPL team</dt><dd>{value(kind, actual, reference)}{changed.actual.includes(kind) && <span className="choice-changed">{differs}</span>}</dd></div>
      </dl>
    </div>)}
  </>;
}
