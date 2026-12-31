import type { Activity } from '../api/team.ts'
import { ROLE_NAMES, type Role } from '../roles.ts'

const role = (value: unknown) =>
  (ROLE_NAMES[value as Role] ?? String(value)).toLowerCase()

/** For the filter, and for how each kind of entry reads after the person's name. */
const KINDS: Record<string, { name: string; words: (e: Activity) => string }> = {
  signed_in: { name: 'Signing in', words: () => 'signed in' },
  signed_up: { name: 'Creating the company', words: () => 'created the company' },
  invite_sent: {
    name: 'Invites sent',
    words: (e) => `invited ${e.target} as ${role(e.detail.role)}`,
  },
  invite_withdrawn: { name: 'Invites cancelled', words: (e) => `cancelled the invite of ${e.target}` },
  invite_accepted: { name: 'Joining', words: (e) => `joined as ${role(e.detail.role)}` },
  role_changed: {
    name: 'Role changes',
    words: (e) => `changed ${e.target} from ${role(e.detail.before)} to ${role(e.detail.after)}`,
  },
  member_removed: { name: 'People removed', words: (e) => `removed ${e.target}` },
  measurement_confirmed: { name: 'Measurements confirmed', words: (e) => `confirmed ${e.target}` },
  project_deleted: { name: 'Projects deleted', words: (e) => `deleted ${e.target}` },
  group_deleted: { name: 'Jobs deleted', words: (e) => `deleted the job ${e.target}` },
  website_added: { name: 'Websites added', words: (e) => `added the website ${e.target}` },
  website_removed: { name: 'Websites removed', words: (e) => `removed the website ${e.target}` },
  website_changed: { name: 'Request page changes', words: () => 'changed the request page' },
  ordering_changed: { name: 'Price changes', words: () => 'changed prices or ordering' },
  payment_started: { name: 'Purchases started', words: () => 'went to pay for credits' },
  plan_ended: { name: 'Plans cancelled', words: () => 'cancelled the plan' },
  payment_asked: { name: 'Payment links', words: (e) => `asked for ${String(e.detail.amount)} for ${e.target}` },
  payment_account_changed: { name: 'Payment accounts', words: () => 'changed the account for payments' },
  key_made: { name: 'API keys made', words: (e) => `made the API key ${e.target}` },
  key_stopped: { name: 'API keys stopped', words: (e) => `stopped the API key ${e.target}` },
  webhook_added: { name: 'Webhooks added', words: (e) => `added a webhook to ${e.target}` },
  webhook_removed: { name: 'Webhooks removed', words: (e) => `removed a webhook to ${e.target}` },
  webhook_changed: {
    name: 'Webhooks switched',
    words: (e) => `switched the webhook to ${e.target} ${e.detail.disabled ? 'off' : 'on'}`,
  },
  customer_invited: { name: 'Customers invited', words: (e) => `sent ${e.target} a link to open an account` },
  customer_removed: { name: 'Customers removed', words: (e) => `closed the access of ${e.target}` },
  project_shared: {
    name: 'Projects shared',
    words: (e) => (e.detail.to === 'nobody' ? `stopped sharing ${e.target}` : `shared ${e.target} with ${String(e.detail.to)}`),
  },
  company_brought: { name: 'Companies brought', words: (e) => `added the company ${e.target}` },
  request_started: { name: 'Requests started', words: () => 'started a request' },
  project_erased: { name: 'Projects erased', words: () => 'erased a project' },
  data_exported: { name: 'Exports made', words: () => 'asked for an export of everything' },
  data_downloaded: { name: 'Exports downloaded', words: () => 'downloaded the export of everything' },
  retention_changed: {
    name: 'Keeping time changes',
    words: (e) => (Number(e.target) ? `set projects to be erased after ${e.target} days` : 'set projects to be kept without a limit'),
  },
  company_closing: { name: 'Closing the company', words: () => 'closed the company' },
  company_kept: { name: 'Keeping the company', words: () => 'kept the company' },
  request_erased: { name: 'Requests erased', words: () => 'erased a request' },
  second_look_asked: {
    name: 'Second looks',
    words: (e) => `asked ${String(e.detail.service)} for a second look at ${e.target}`,
  },
  report_made: {
    name: 'Reports made',
    words: (e) => `made report ${String(e.detail.version)} of ${e.target}`,
  },
  exported: {
    name: 'Files for other programs',
    words: (e) => `exported ${e.target} as ${String(e.detail.kind).toUpperCase()}`,
  },
  company_changed: { name: 'Branding changes', words: () => 'changed the branding' },
  logo_changed: { name: 'Logo changes', words: () => 'changed the logo' },
  password_changed: { name: 'Password changes', words: () => 'changed their password' },
  two_step_on: { name: 'Two-step sign-in on', words: () => 'switched two-step sign-in on' },
  two_step_off: { name: 'Two-step sign-in off', words: () => 'switched two-step sign-in off' },
  recovery_codes_made: { name: 'New recovery codes', words: () => 'made new recovery codes' },
}

export const ACTIVITY_KINDS = Object.entries(KINDS).map(([action, { name }]) => ({ action, name }))

/** One entry in plain words, without the person's name. */
export const activityWords = (entry: Activity): string =>
  // A newer server may write kinds this page does not know yet.
  KINDS[entry.action]?.words(entry) ?? `${entry.action.replaceAll('_', ' ')} ${entry.target}`.trim()
