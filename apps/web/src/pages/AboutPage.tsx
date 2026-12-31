import { PageHeader } from '../components/PageHeader';
import { Skeleton } from '../components/ui/skeleton';
import { useAuth } from '../contexts/AuthContext';
import { useHomeGames } from '../hooks/useHomeGames';
import { potentialPoints } from '../lib/coupon';

const EXAMPLES: ReadonlyArray<{ odds: number; note: string }> = [
  { odds: 1.5, note: 'Short-priced favourite' },
  { odds: 2.5, note: 'Even-ish call' },
  { odds: 6.0, note: 'Outsider' },
  { odds: 13.0, note: 'Long shot — big reward' },
];

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-border bg-surface p-5">
      <h2 className="text-base font-semibold text-text-primary font-sans tracking-tight mb-3">{title}</h2>
      {children}
    </div>
  );
}

/** Every format settles on this score (Batch 278), so both views carry the line. */
function NinetyMinuteRule() {
  return (
    <li>
      <strong className="text-text-primary">A match counts the score after 90 minutes</strong> and
      stoppage time. In a cup tie, extra time and penalties never count.
    </li>
  );
}

/**
 * Batch 294: the owner's void rule (decision 3, 24 Dec 2026), applied by the app at Monday
 * 00:00. The reserve clause shows only once a week takes a reserve, like the reserve rules.
 */
function VoidDeadlineRule({ reserve }: { reserve: boolean }) {
  return (
    <li>
      <strong className="text-text-primary">
        A match not played by the Monday 00:00 that ends its week counts as void
      </strong>
      {reserve ? ', and a reserve can come in for it.' : '.'} A late result for a match played in
      time still counts.
    </li>
  );
}

/** The one-pick format: today's five rules, unchanged, and the 90-minute rule. */
function OnePickRules() {
  return (
    <ul className="space-y-2 text-sm font-sans leading-snug text-text-secondary">
      <li>
        <strong className="text-text-primary">One pick a week.</strong> Choose a single selection — a
        match result (1X2) or Both Teams to Score — from this Saturday's slate.
      </li>
      <li>
        <strong className="text-text-primary">First come, first served.</strong> No two members of a
        leaderboard can hold the same selection. Once it's taken, it's gone.
      </li>
      <li>
        <strong className="text-text-primary">Odds freeze when you pick.</strong> Your price is locked in
        the moment you grab it, even if it drifts later.
      </li>
      <li>
        <strong className="text-warning">Picks lock at 14:30</strong> on Saturday. After that you can't
        change your selection.
      </li>
      <li>
        <strong className="text-text-primary">Win → odds × 10 points</strong> (rounded). Longer odds pay
        more. Lose or void → nothing. Season total is cumulative.
      </li>
      <NinetyMinuteRule />
    </ul>
  );
}

/**
 * Batch 284: the Fantasy reserve's four rules, shown once a member's week takes a reserve
 * (the week read's `reserve_available`), so nothing new appears before its first week.
 */
function ReserveRules() {
  return (
    <Section title="Fantasy reserve">
      <ul className="space-y-2 text-sm font-sans leading-snug text-text-secondary">
        <li>
          <strong className="text-text-primary">One optional reserve</strong> as a seventh pick, from
          a different match to your six. Its price freezes when you save, and until 12:00 you can
          change it, remove it or swap it with a starter.
        </li>
        <li>
          <strong className="text-text-primary">It comes in if a starter's match is called off</strong>{' '}
          (postponed, abandoned or made void) and scores its own result in that pick's place. It
          covers one called-off pick only, and never an empty slot.
        </li>
        <li>
          <strong className="text-text-primary">If all six starters play, it scores nothing</strong>,
          even if it wins.
        </li>
        <li>
          <strong className="text-text-primary">Others see it from 12:00</strong>, marked as your
          reserve. A reserve that isn't needed is left out of your stats.
        </li>
      </ul>
    </Section>
  );
}

function TwoGameRules({
  reserve = false,
  voidRule = false,
}: {
  reserve?: boolean;
  voidRule?: boolean;
}) {
  return (
    <>
      <Section title="Two games a week">
        <p className="text-sm font-sans leading-snug text-text-secondary">
          Each week has two games: a Group pick for the coupon, and up to six Fantasy picks for
          points. Pay what you owe, including any earlier weeks, before you pick in either.
        </p>
      </Section>

      <Section title="Group pick (locks Sat 14:30)">
        <ul className="space-y-2 text-sm font-sans leading-snug text-text-secondary">
          <li>
            <strong className="text-text-primary">One pick each</strong> from Saturday's 15:00 games: a
            match result or Both Teams to Score.
          </li>
          <li>
            <strong className="text-text-primary">One match, one member.</strong> Once someone picks a
            match, nobody else can pick from it. Everyone can see who has picked what.
          </li>
          <li>
            <strong className="text-text-primary">No prices, no points.</strong> Every member's pick goes
            on one coupon, which lands if no pick loses. A void pick doesn't count against it.
          </li>
          <li>
            <strong className="text-text-primary">You can change your pick</strong> until 14:30.
          </li>
        </ul>
      </Section>

      <Section title="Fantasy picks (locks Sat 12:00)">
        <ul className="space-y-2 text-sm font-sans leading-snug text-text-secondary">
          <li>
            <strong className="text-text-primary">Up to six picks</strong> from games kicking off between
            Saturday 12:30 and Sunday night, including Spain, Italy, Germany and France. Each pick must
            be from a different match.
          </li>
          <li>
            <strong className="text-text-primary">Others can pick the same as you</strong>, and your Group
            pick can be one of them. Nobody sees your picks until 12:00.
          </li>
          <li>
            <strong className="text-text-primary">Your price freezes when you save.</strong> If you change
            a pick, you take the price at that moment.
          </li>
          <li>
            <strong className="text-text-primary">Each winner scores price × 10</strong>, rounded. Losing
            and void picks score nothing. Your points go into the season table, and the highest total
            wins the week.
          </li>
        </ul>
      </Section>

      {reserve && <ReserveRules />}

      <Section title="Every match">
        <ul className="space-y-2 text-sm font-sans leading-snug text-text-secondary">
          <NinetyMinuteRule />
          {voidRule && <VoidDeadlineRule reserve={reserve} />}
        </ul>
      </Section>

      {/* Batch 298: the prize, in the words of the Standings money card. */}
      <Section title="Prize">
        <p className="text-sm font-sans leading-snug text-text-secondary">
          Every weekly fee goes into the season’s prize fund. It all goes to the season’s winner,
          and a tie splits it. You pay the organiser through the league’s payment link; the app
          records what has been paid and never holds or moves money.
        </p>
      </Section>
    </>
  );
}

export function AboutPage() {
  const { player } = useAuth();
  // The same query Home reads (cached): one row per league the member plays, legacy included.
  // A failed read falls back to the one-pick rules, which is what this page showed before.
  const { data, isPending, isError } = useHomeGames(player?.id);
  const leagues = data?.leagues ?? [];
  const twoGame = !isError && leagues.some((league) => league.two_games_enabled);
  const alsoOnePick = twoGame && leagues.some((league) => !league.two_games_enabled);
  const reserve =
    twoGame &&
    leagues.some((league) =>
      league.games.some((game) => game.game_kind === "fantasy" && game.reserve_available),
    );
  // Batch 294: the void rule shows only once the API says it applies it; the web goes live
  // before the API ships, and must not promise a rule nothing applies yet.
  const voidRule = twoGame && leagues.some((league) => league.games.some((game) => game.void_rule));
  const waiting = !!player && isPending;

  return (
    <div className="max-w-xl space-y-6">
      <PageHeader title="About & scoring rules" back={{ to: '/settings' }} />

      {waiting ? (
        <Skeleton className="h-48 w-full" aria-label="Loading the rules" />
      ) : twoGame ? (
        <>
          <TwoGameRules reserve={reserve} voidRule={voidRule} />
          {alsoOnePick && (
            <Section title="Your other leagues">
              <OnePickRules />
            </Section>
          )}
        </>
      ) : (
        <Section title="How it works">
          <OnePickRules />
        </Section>
      )}

      <Section title={twoGame ? 'If a Fantasy pick wins' : 'If your pick wins'}>
        <table className="w-full border-collapse text-xs font-sans" aria-label="Odds to points examples">
          <thead>
            <tr className="border-b border-border">
              <th scope="col" className="py-1 text-left text-caption font-medium uppercase tracking-wider text-text-muted">
                Odds
              </th>
              <th scope="col" className="py-1 text-left text-caption font-medium uppercase tracking-wider text-text-muted">
                Example
              </th>
              <th scope="col" className="w-16 py-1 text-right text-caption font-medium uppercase tracking-wider text-text-muted">
                Points
              </th>
            </tr>
          </thead>
          <tbody>
            {EXAMPLES.map((ex) => (
              <tr key={ex.odds} className="border-b border-border/30">
                <td className="py-1.5 font-mono text-text-primary tabular-nums">{ex.odds.toFixed(2)}</td>
                <td className="py-1.5 text-caption text-text-muted">{ex.note}</td>
                <td className="py-1.5 text-right">
                  <span className="inline-block rounded-full bg-primary/[0.08] dark:bg-primary/15 px-1.5 py-0.5 font-mono text-caption font-semibold leading-4 text-text-primary">
                    {potentialPoints(ex.odds)}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section title="Your data">
        <ul className="space-y-2 text-sm font-sans leading-snug text-text-secondary">
          <li>
            <strong className="text-text-primary">What's kept.</strong> Your display name, your PIN
            (only as a one-way hash), your leagues and picks, your notification settings and the
            devices you sign in on.
          </li>
          <li>
            <strong className="text-text-primary">Take a copy or leave.</strong> Settings lets you
            download all of it, or delete your account. Deleting removes your name and details at
            once; your past picks stay in each league's tables as "Former member", so everyone
            else's standings still add up.
          </li>
          <li>
            <strong className="text-text-primary">Backups.</strong> Any backup of the database is
            kept for no more than 90 days, so details you delete can remain in a backup until it
            expires.
          </li>
        </ul>
      </Section>
    </div>
  );
}
