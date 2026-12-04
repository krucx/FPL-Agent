export type Player = {
  id: number; web_name: string; full_name: string; club_name: string; club_code: string;
  position: string; price: number; availability: string; photo_url: string | null;
  badge_url: string | null; projected_points?: number | null;
};

export const fold = (value: string) => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[øØ]/g, "o").replace(/[æÆ]/g, "ae").replace(/[ß]/g, "ss").toLowerCase();
const positions: Record<string, string> = { gk: "goalkeeper", goalie: "goalkeeper", def: "defender", mid: "midfielder", fwd: "forward", fw: "forward" };
const positionFor = (term: string) => positions[term] ?? (Object.keys(positions).find((key) => positions[key] === term) ? term : ["goalkeeper", "defender", "midfielder", "forward"].find((p) => p.startsWith(term) && term.length > 1));
const words = (value: string) => fold(value).split(/[^a-z0-9]+/).filter(Boolean);

function distance(a: string, b: string): number {
  const row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    let previous = row[0]!; row[0] = i;
    for (let j = 1; j <= b.length; j++) { const old = row[j]!; row[j] = Math.min(row[j]! + 1, row[j - 1]! + 1, previous + (a[i - 1] === b[j - 1] ? 0 : 1)); previous = old; }
  }
  return row[b.length]!;
}

function rank(player: Player, query: string): number {
  const fields = [player.web_name, player.full_name, player.club_name, player.club_code].map(fold);
  const names = [player.web_name, player.full_name].map(fold);
  const terms = fold(query).trim().split(/\s+/).filter(Boolean);
  let worst = 0;
  for (const term of terms) {
    if (positionFor(term) && fold(player.position).includes(positionFor(term)!)) continue;
    const score = fields.some((field) => field === term) ? 0
      : names.some((field) => field.startsWith(term)) ? 1
      : fields.some((field) => words(field).some((word) => word.startsWith(term))) ? 2
      : fields.some((field) => words(field).some((word) => distance(term, word) <= (term.length > 5 ? 2 : 1))) ? 3 : 99;
    worst = Math.max(worst, score);
    if (score === 99) return score;
  }
  return worst;
}

export function rankPlayers(players: Player[], query: string): Player[] {
  return players.map((player) => ({ player, score: rank(player, query) })).filter((x) => x.score < 99)
    .sort((a, b) => a.score - b.score || ((b.player.projected_points ?? -Infinity) - (a.player.projected_points ?? -Infinity)) || b.player.price - a.player.price || a.player.id - b.player.id)
    .map((x) => x.player);
}

export function searchChips(query: string, players: Player[] = []): string[] {
  return query.trim().split(/\s+/).flatMap((term) => {
    const pos = positionFor(fold(term));
    if (pos) return [`Position: ${pos[0]!.toUpperCase()}${pos.slice(1)}`];
    const club = players.find((player) => fold(player.club_code) === fold(term) || words(player.club_name).some((word) => word.startsWith(fold(term))));
    if (club) return [`Club: ${club.club_name}`];
    return [];
  });
}
