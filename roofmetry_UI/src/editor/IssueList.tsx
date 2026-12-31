import { STEP_NAMES, useEditor } from './context.ts'
import { placeOfIssue, stepOf, textOf } from './issues.ts'
import type { Issue } from './types.ts'

/** What is left to do or to check, each with a way to its place and its step. */
export function IssueList({ issues, onLook }: { issues: Issue[]; onLook: (issue: Issue) => void }) {
  const { state, viewer, goTo } = useEditor()
  const { outline, result } = state
  return (
    <ul className="issues">
      {issues.map((issue, i) => {
        const step = stepOf(issue)
        const place = placeOfIssue(issue, outline)
        const text = textOf(issue, outline, result)
        return (
          <li key={`${issue.code} ${issue.section_id} ${issue.edge_key} ${i}`} className={issue.level}>
            {place.length > 0 ? (
              <button
                type="button"
                title="Show it on the image"
                onClick={() => {
                  onLook(issue)
                  viewer.show(place)
                }}
              >
                {text}
              </button>
            ) : (
              <span>{text}</span>
            )}
            {step && (
              <button type="button" className="go" onClick={() => goTo(step)}>
                Go to {STEP_NAMES[step]}
              </button>
            )}
          </li>
        )
      })}
    </ul>
  )
}
