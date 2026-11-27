import { RotateCw } from 'lucide-react'

/**
 * What a panel shows when its data did not arrive, arrived empty, or could not
 * be refreshed, so it never sits blank or passes a failure off as "nothing yet".
 * Wrap-up review, 27 Nov 2026: News and Commodities left the panel blank when
 * the fetch failed, and the watchlist said "No stocks in watchlist yet" when it
 * could not be read at all.
 *
 * LoadError says in plain words what failed. The server's own reason sits under
 * it in small type, by the same rule as ErrorBoundary: a reason someone can
 * read out to us is worth more than a tidy screen. api.js rejects with that
 * reason as a plain string; anything else falls back to its message.
 */
export function LoadError({ children, error, onRetry, retrying = false, className = '' }) {
  const reason = error == null ? '' : String(error?.message ?? error)
  return (
    <div role="alert" className={`banner-error flex-wrap ${className}`}>
      <div className="min-w-0 flex-1">
        <p>{children}</p>
        {reason && <p className="text-[11px] text-red-300/70 mt-0.5 break-words">{reason}</p>}
      </div>
      {onRetry && (
        // Called with no arguments: refetch() would otherwise receive the click
        // event as its options object.
        <button type="button" onClick={() => onRetry()} disabled={retrying}
                className="btn-ghost text-xs flex items-center gap-1.5 shrink-0">
          <RotateCw size={12} className={retrying ? 'animate-spin' : undefined} aria-hidden="true" />
          Try again
        </button>
      )}
    </div>
  )
}

/**
 * A whole panel whose own fetch failed: its heading, then LoadError. Panels on
 * the stock page and the dashboard returned null when their fetch failed,
 * which looks exactly like a panel with nothing to say (review round 2,
 * 27 Nov 2026).
 */
export function PanelError({ title, error, onRetry, retrying = false, children, className = '' }) {
  return (
    <div className={`card space-y-3 ${className}`}>
      {title && <h2 className="font-semibold text-sm">{title}</h2>}
      <LoadError error={error} onRetry={onRetry} retrying={retrying}>{children}</LoadError>
    </div>
  )
}

/** Loaded fine, with nothing in it: say so instead of drawing an empty panel. */
export function LoadEmpty({ children, className = '' }) {
  return <p className={`text-sm text-gray-500 ${className}`}>{children}</p>
}

/**
 * The data on screen is from an earlier load because the latest refresh failed.
 * React Query keeps the last good data when a refetch fails, so without this
 * note a price from minutes ago reads as the current one.
 */
export function StaleNote({ children, onRetry, retrying = false, className = '' }) {
  return (
    <p role="status" className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-amber-400 ${className}`}>
      <span>{children || "Couldn't refresh just now. Showing what loaded earlier."}</span>
      {onRetry && (
        <button type="button" onClick={() => onRetry()} disabled={retrying}
                className="underline underline-offset-2 hover:text-amber-300 disabled:opacity-50">
          {retrying ? 'Trying…' : 'Try again'}
        </button>
      )}
    </p>
  )
}
