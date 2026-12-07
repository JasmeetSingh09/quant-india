import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { deleteAccount } from '../api'
import { useAuth } from '../AuthContext'

/**
 * DeleteAccount — the DPDP right to erasure, one click from the account email.
 *
 * A Yes / No pop-up is the confirmation (owner's choice, Dec 2026; it replaced
 * typing DELETE): the action removes the portfolios, watchlist, theses,
 * simulations, share links, email address and the sign-in itself, and none of
 * it can be restored. "No" is focused first, so Enter never deletes by accident.
 */
export default function DeleteAccount() {
  const { signOut } = useAuth()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const close = () => { if (!busy) { setOpen(false); setError(null) } }

  useEffect(() => {
    if (!open) return
    const onKey = e => { if (e.key === 'Escape') close() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const run = async () => {
    setBusy(true); setError(null)
    try {
      await deleteAccount()
      await signOut()
      window.location.assign('/')
    } catch (e) {
      setError(String(e))
      setBusy(false)
    }
  }

  return (
    <>
      <button onClick={() => setOpen(true)}
              className="text-[11px] text-gray-600 hover:text-red-400 underline-offset-2 hover:underline">
        Delete account
      </button>

      {open && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4"
             onClick={close}>
          <div role="alertdialog" aria-modal="true" aria-labelledby="del-title"
               aria-describedby="del-body" onClick={e => e.stopPropagation()}
               className="w-full max-w-sm space-y-3 rounded-xl border border-red-900/60 bg-gray-950 p-4 shadow-xl">
            <h2 id="del-title" className="text-sm font-semibold text-gray-100">
              Delete your account?
            </h2>
            <p id="del-body" className="text-xs text-red-200/90 leading-relaxed">
              This permanently deletes your portfolios, watchlist, theses, simulations,
              share links, email settings and your sign-in. It cannot be undone.
            </p>
            {error && <p className="text-xs text-red-400">{error}</p>}
            <div className="flex justify-end gap-2">
              <button autoFocus onClick={close} disabled={busy}
                      className="text-xs px-3 py-1.5 rounded border border-gray-700 text-gray-200 hover:bg-gray-800 disabled:opacity-40">
                No
              </button>
              <button onClick={run} disabled={busy}
                      className="text-xs px-3 py-1.5 rounded bg-red-700 text-white hover:bg-red-600 disabled:opacity-40">
                {busy ? 'Deleting…' : 'Yes, delete'}
              </button>
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  )
}
