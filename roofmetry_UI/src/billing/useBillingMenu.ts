import { useCallback } from 'react'
import { getAccounts, getBilling } from '../api/billing.ts'
import { useLoad } from '../api/useLoad.ts'

/** The name of the menu item, or null for none. While billing is off no screen speaks of
 * credits, but a company can still take payments from its own customers. */
export function useBillingMenu(owner: boolean): 'Billing' | 'Payments' | null {
  const { data } = useLoad(
    useCallback(
      async (signal: AbortSignal) => {
        if (!owner) return null
        const [billing, { accounts, can_connect }] = await Promise.all([getBilling(signal), getAccounts(signal)])
        if (billing.enabled) return 'Billing'
        return accounts.length + can_connect.length > 0 ? 'Payments' : null
      },
      [owner],
    ),
  )
  return data
}
