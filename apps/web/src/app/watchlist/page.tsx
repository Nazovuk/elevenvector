import type { Metadata } from "next";
import Link from "next/link";

import { OwnerAuthorizationError } from "@/auth";
import { removeFixtureFromWatchlist } from "@/app/watchlist/actions";
import { OwnerSessionControl } from "@/components/owner-session-control";
import { PageHeader, Section } from "@/components/ui";
import { WATCHLIST_LIST_LIMIT } from "@/lib/db";
import { displayTimestamp, humanize } from "@/lib/format";
import { getOwnerWatchlist } from "@/lib/watchlist";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Watchlist" };

function resultLabel(home: number | null, away: number | null): string {
  return home === null || away === null ? "Result unavailable" : `${home}–${away}`;
}

export default async function WatchlistPage() {
  let watchlist;
  try {
    watchlist = await getOwnerWatchlist();
  } catch (error) {
    if (!(error instanceof OwnerAuthorizationError)) throw error;
    return <>
      <PageHeader eyebrow="Personal state" title="Watchlist" description="Save canonical fixtures to review later." />
      <Section title="Owner sign-in required">
        <div className="panel-body owner-access-panel">
          <p>Sign in with the approved GitHub account to read private watchlist state.</p>
          <OwnerSessionControl authenticated={false} />
        </div>
      </Section>
    </>;
  }

  return <>
    <PageHeader eyebrow="Personal state" title="Watchlist" description="Saved review intent with each fixture’s current canonical state." actions={<Link className="watchlist-discover" href="/">Browse Today</Link>} />
    {!watchlist.data.length ? <section className="empty-state">
      <div><p className="eyebrow">Watchlist</p><h2>Nothing saved yet</h2><p>Save a fixture to review it later.</p><Link className="watchlist-discover" href="/">Browse Today</Link></div>
    </section> : <Section title="Saved fixtures" meta={`${watchlist.data.length} of ${WATCHLIST_LIST_LIMIT}`}>
      <div className="watchlist-list">
        {watchlist.data.map((item) => <article className="watchlist-item" key={item.fixtureId}>
          <div className="watchlist-item-main">
            <span className="competition-label">{item.competition}</span>
            <h2><Link href={`/matches/${item.fixtureId}?mode=SHADOW`}>{item.homeTeam} <span>vs</span> {item.awayTeam}</Link></h2>
            <div className="watchlist-times"><time dateTime={item.kickoffAt}>{displayTimestamp(item.kickoffAt)}</time><span>Saved {displayTimestamp(item.savedAt)}</span></div>
          </div>
          <dl className="watchlist-current-state">
            <div><dt>Lifecycle</dt><dd>{humanize(item.fixtureStatus)}</dd></div>
            <div><dt>Result</dt><dd>{item.resultFinality ? `${resultLabel(item.homeScore, item.awayScore)} · ${humanize(item.resultFinality)}` : "Pending"}</dd></div>
            <div><dt>Forecast</dt><dd>{item.forecastAvailable ? "Available" : "Unavailable"}</dd></div>
            <div><dt>Support</dt><dd>{humanize(item.supportState)}</dd></div>
            <div><dt>Decision</dt><dd>{humanize(item.decisionState)}</dd></div>
          </dl>
          <div className="watchlist-item-actions">
            <Link href={`/matches/${item.fixtureId}?mode=SHADOW`}>Open detail</Link>
            <form action={removeFixtureFromWatchlist}>
              <input type="hidden" name="fixtureId" value={item.fixtureId} />
              <button type="submit" aria-label={`Remove ${item.homeTeam} versus ${item.awayTeam} from Watchlist`}>Remove</button>
            </form>
          </div>
        </article>)}
      </div>
    </Section>}
  </>;
}
