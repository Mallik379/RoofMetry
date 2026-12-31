import { useState } from 'react'

type Place = 'editor' | 'pages'
const key = (place: Place) => `menu-folded-${place}`

function remembered(place: Place): boolean {
  try {
    const stored = localStorage.getItem(key(place))
    if (stored !== null) return stored === 'yes'
  } catch {
    // The browser keeps nothing: use what each place starts with.
  }
  return place === 'editor'
}

/** Is the menu a narrow bar? The editor starts folded and the other pages open; what the
 * person chooses is remembered for each of the two. */
export function useFold(place: Place): [boolean, () => void] {
  const [folded, setFolded] = useState(() => ({
    editor: remembered('editor'),
    pages: remembered('pages'),
  }))
  function toggle() {
    const next = !folded[place]
    setFolded({ ...folded, [place]: next })
    try {
      localStorage.setItem(key(place), next ? 'yes' : 'no')
    } catch {
      // It still folds, but only until the page is loaded again.
    }
  }
  return [folded[place], toggle]
}
