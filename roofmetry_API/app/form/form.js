// The request form of a company: address or drawing, the building, the person's details.
const root = `/api/public/${encodeURIComponent(document.body.dataset.key)}`
// Inside the app, for a customer who is signed in: their name and email are known there.
const mine = document.body.dataset.mine === 'yes'
const top_ = document.getElementById('top')
const main = document.getElementById('main')
const say = (words) => { document.getElementById('say').textContent = words }  // for screen readers
const STEPS = ['Address or drawing', 'Your building', 'Your details']
const now = { step: 0, address: '', places: [], place: null, near: null, picked: null, corners: null,
  spot: null, editing: false, file: null, wanted: new Set(), details: {}, error: '', busy: false }
let info

// Text always goes in as text, never as HTML.
function h(tag, attrs = {}, ...inside) {
  const svg = ['svg', 'image', 'polygon', 'circle'].includes(tag)
  const node = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag)
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v)
    else if (['checked', 'disabled', 'required', 'value'].includes(k)) node[k] = v
    else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v)
  }
  node.append(...inside.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false))
  return node
}

async function ask(url, options) {
  let answer
  try {
    answer = await fetch(url, options)
  } catch {
    throw new Error('There is no connection right now. Try again in a moment.')
  }
  const body = await answer.json().catch(() => ({}))
  if (!answer.ok) throw new Error(body.message || 'Something went wrong. Please try again.')
  return body
}

async function during(work, words) {
  if (now.busy) return
  const step = now.step
  Object.assign(now, { busy: true, error: '' })
  draw(false)
  say(words)
  try {
    await work()
  } catch (problem) {
    now.error = problem.message
  }
  now.busy = false
  say('')
  draw(now.step !== step)
}

const go = (step) => { now.step = step; now.error = ''; draw(true) }

function money(amount) {
  const style = new Intl.NumberFormat(undefined, { style: 'currency', currency: info.currency })
  return style.format(amount / 10 ** style.resolvedOptions().maximumFractionDigits)
}

const priceOf = (offer) =>
  offer.product === 'roof' && now.file && info.drawing_price ? info.drawing_price : offer.amount_minor

function total() {
  const prices = info.offers.filter((o) => now.wanted.has(o.product)).map(priceOf)
  return prices.length && prices.every(Boolean) ? prices.reduce((a, b) => a + b, 0) : null
}

// --- step 1 ---------------------------------------------------------------------------

function whereStep() {
  const search = (event) => {
    event.preventDefault()
    during(async () => {
      now.places = (await ask(`${root}/address/search?${new URLSearchParams({ q: now.address })}`)).matches
      if (now.places.length === 1) await open(now.places[0])
    }, 'Searching…').then(() => {
      const choice = document.getElementById('which')
      if (choice && !now.error) choice.focus()
    })
  }
  return h('div', { class: 'side alone' },
    title('Where is the building?'), problem(),
    h('form', { onsubmit: search },
      h('label', { for: 'address' }, 'Address'),
      h('input', { id: 'address', value: now.address, required: true, maxlength: 100, autocomplete: 'street-address',
        placeholder: '12 Sample St, Lexington, KY', oninput: (e) => { now.address = e.target.value } }),
      h('button', { class: 'main', id: 'find', 'aria-disabled': now.busy }, now.busy ? 'Searching…' : 'Find my building')),
    now.places.length > 1 && [
      h('h3', { id: 'which', tabindex: -1 }, `${now.places.length} places found. Which one is it?`),
      now.places.map((p, i) => h('button', { type: 'button', id: `place-${i}`, onclick: () => during(() => open(p), 'Looking for the building…') }, p.label))],
    info.drawing && [
      h('h3', {}, 'Or send a drawing or a photo'),
      h('label', { for: 'file' }, 'PDF, DXF or picture, up to 10 MB'),
      h('input', { id: 'file', type: 'file', accept: '.pdf,.dxf,.png,.jpg,.jpeg,.webp,.tif,.tiff', onchange: takeFile })])
}

function takeFile(event) {
  const [file] = event.target.files
  if (!file) return
  if (file.size > 10 * 1024 * 1024) {
    now.error = 'This file is larger than 10 MB. Choose a smaller one.'
    return draw(false)
  }
  Object.assign(now, { file, place: null, near: null })
  go(1)
}

async function open(place) {
  const near = await ask(`${root}/address/buildings?${new URLSearchParams({ lon: place.lon, lat: place.lat })}`)
  if (!near.photo && !near.buildings.length)
    throw new Error('There is no photo of this place.' + (info.drawing ? ' Send a drawing or a photo instead.' : ''))
  const mine = near.buildings.find((b) => b.contains_point)
  Object.assign(now, { place, near, file: null, picked: mine ? mine.id : null, corners: null, spot: null,
    editing: false, step: 1 })
}

// --- step 2 ---------------------------------------------------------------------------

const cornersOf = (id) => now.near.buildings.find((b) => b.id === id).corners.map((c) => ({ ...c }))
// While the outline is corrected, the building fills the picture: corners fit a finger.
function closeUp(corners) {
  const xs = corners.map((c) => c.x), ys = corners.map((c) => c.y)
  const [left, right, up, down] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
  const size = Math.min(1200, Math.max(right - left, down - up) * 1.8 + 40)
  const keep = (v) => Math.min(1200 - size, Math.max(0, v))
  return { x: keep((left + right - size) / 2), y: keep((up + down - size) / 2), size }
}
const points = (corners) => corners.map((c) => `${c.x},${c.y}`).join(' ')

const ARROWS = { ArrowLeft: [-4, 0], ArrowRight: [4, 0], ArrowUp: [0, -4], ArrowDown: [0, 4] }

function photo() {
  const side = 1200
  const view = now.editing ? now.view : { x: 0, y: 0, size: side }
  const svg = h('svg', { viewBox: `${view.x} ${view.y} ${view.size} ${view.size}`, role: 'group', 'aria-label': 'Photo of the place' })
  const at = (event) => {
    const box = svg.getBoundingClientRect()
    const keep = (v) => Math.min(side, Math.max(0, v))
    return { x: keep(view.x + (event.clientX - box.left) / box.width * view.size),
      y: keep(view.y + (event.clientY - box.top) / box.height * view.size) }
  }
  if (now.near.photo) {
    svg.append(h('image', { href: now.near.photo.url, width: side, height: side, onclick: (event) => {
      if (now.editing) return
      Object.assign(now, { spot: at(event), picked: null, corners: null })
      draw(false)
    } }))
  }
  if (!now.editing) {
    now.near.buildings.forEach((b, i) => {
      const pick = () => { Object.assign(now, { picked: b.id, corners: null, spot: null }); draw(false) }
      const shown = now.picked === b.id && now.corners ? now.corners : b.corners
      svg.append(h('polygon', { points: points(shown), class: now.picked === b.id ? 'picked' : '', tabindex: 0,
        role: 'button', 'aria-pressed': now.picked === b.id, 'aria-label': `Building ${i + 1}${b.contains_point ? ', at the address' : ''}`, id: `b-${i}`, onclick: pick,
        onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick() } } }))
    })
    if (now.spot) {
      const spot = h('circle', { cx: now.spot.x, cy: now.spot.y, r: 16, id: 'spot', tabindex: 0, role: 'button',
        'aria-label': 'The place you marked. Move it with the arrow keys' })
      spot.addEventListener('keydown', (e) => {
        const step = ARROWS[e.key]
        if (!step) return
        e.preventDefault()
        const keep = (v) => Math.min(side, Math.max(0, v))
        now.spot = { x: keep(now.spot.x + 3 * step[0]), y: keep(now.spot.y + 3 * step[1]) }
        spot.setAttribute('cx', now.spot.x); spot.setAttribute('cy', now.spot.y)
      })
      svg.append(spot)
    }
    return svg
  }
  const shape = h('polygon', { class: 'picked', points: points(now.corners) })
  svg.append(shape)
  now.corners.forEach((corner, i) => {
    const next = now.corners[(i + 1) % now.corners.length]
    const middle = { x: (corner.x + next.x) / 2, y: (corner.y + next.y) / 2 }
    svg.append(h('circle', { class: 'add', cx: middle.x, cy: middle.y, r: view.size * 0.022, tabindex: 0, role: 'button', id: `a-${i}`,
      'aria-label': `Add a corner after corner ${i + 1}`,
      onclick: () => { now.corners.splice(i + 1, 0, middle); draw(false) },
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.target.dispatchEvent(new Event('click')) } } }))
  })
  now.corners.forEach((corner, i) => {
    const dot = h('circle', { cx: corner.x, cy: corner.y, r: view.size * 0.032, tabindex: 0, role: 'button', id: `c-${i}`,
      'aria-label': `Corner ${i + 1}. Move it with the arrow keys, remove it with Delete` })
    const move = (to) => {
      Object.assign(corner, to)
      dot.setAttribute('cx', corner.x); dot.setAttribute('cy', corner.y)
      shape.setAttribute('points', points(now.corners))
    }
    dot.addEventListener('pointerdown', (e) => { dot.setPointerCapture(e.pointerId) })
    dot.addEventListener('pointermove', (e) => { if (dot.hasPointerCapture(e.pointerId)) move(at(e)) })
    dot.addEventListener('pointerup', () => draw(false))
    dot.addEventListener('keydown', (e) => {
      const step = ARROWS[e.key]
      if (step) { e.preventDefault(); move({ x: corner.x + step[0], y: corner.y + step[1] }) }
      if (e.key === 'Delete' && now.corners.length > 3) {
        now.corners.splice(i, 1)
        draw(false)
        say(`Corner removed. ${now.corners.length} corners are left.`)
        document.getElementById(`c-${Math.min(i, now.corners.length - 1)}`).focus()
      }
    })
    svg.append(dot)
  })
  return svg
}

function buildingStep() {
  const offers = info.offers.map((o) => h('label', { class: 'tick' },
    h('input', { type: 'checkbox', id: `p-${o.product}`, checked: now.wanted.has(o.product), onchange: (e) => {
      if (e.target.checked) now.wanted.add(o.product); else now.wanted.delete(o.product)
      draw(false)
      say(total() ? `Total ${money(total())}` : '')
    } }),
    h('span', {}, o.words), priceOf(o) ? money(priceOf(o)) : null))
  const sum = total()
  const next = () => {
    now.editing = false
    if (!now.wanted.size) now.error = 'Choose what you need.'
    else if (!now.file && !now.picked && !now.spot) now.error = 'Tap your building on the photo first.'
    else return go(2)
    draw(false)
  }
  const which = now.file
    ? [title('Your file'), problem(), h('p', {}, now.file.name)]
    : [title(now.picked ? 'Is this your building?' : 'Tap your building'), problem(),
      h('p', {}, `${now.place.label}. ${now.picked ? 'Tap another building if this is the wrong one.' : ''}`),
      now.editing && h('p', { class: 'small' }, 'Drag the yellow corners. Tap a white point to add a corner.'),
      // Without a mouse, a place that has no outline is marked from here.
      !now.picked && !now.spot && now.near.photo && h('button', { type: 'button', id: 'mark', onclick: () => {
        now.spot = { x: 600, y: 600 }
        draw(false)
        document.getElementById('spot').focus()
      } }, 'Mark the middle of the photo'),
      now.picked && h('button', { type: 'button', id: 'edit', onclick: () => {
        now.editing = !now.editing
        if (now.editing && !now.corners) now.corners = cornersOf(now.picked)
        if (now.editing) now.view = closeUp(now.corners)
        draw(false)
      } }, now.editing ? 'The outline is right now' : 'The outline is not right')]
  return [
    !now.file && h('div', { class: 'photo' }, photo(), now.near.photo && h('p', {}, `Photo: ${now.near.photo.attribution}`)),
    h('div', { class: now.file ? 'side alone' : 'side' }, which,
      h('h3', {}, 'What do you need?'), offers,
      sum && h('p', { class: 'total' }, h('span', {}, 'Total'), h('b', {}, money(sum))),
      sum && info.pay_first && h('p', { class: 'small' }, 'You pay before the work starts.'),
      h('button', { class: 'main', type: 'button', id: 'next', onclick: next }, 'Next, your details'),
      h('button', { type: 'button', onclick: () => go(0) }, 'Back'))]
}

// --- step 3 ---------------------------------------------------------------------------

function detailsStep() {
  const field = (name, words, more = {}) => [
    h('label', { for: name }, words),
    h(name === 'note' ? 'textarea' : 'input', { id: name, value: now.details[name] || '', ...more,
      oninput: (e) => { now.details[name] = e.target.value } })]
  return h('form', { class: 'side alone', onsubmit: send },
    title('Your details'), problem(),
    field('contact_name', 'Name', { required: true, maxlength: 120, autocomplete: 'name' }),
    !mine && field('contact_email', 'Email', { required: true, maxlength: 254, type: 'email', autocomplete: 'email' }),
    field('contact_phone', 'Phone (if you like)', { maxlength: 40, type: 'tel', autocomplete: 'tel' }),
    field('note', 'Anything we should know? (if you like)', { maxlength: 1000, rows: 3 }),
    h('div', { class: 'trap', 'aria-hidden': 'true' },
      h('label', { for: 'fax' }, 'Leave this empty'),
      h('input', { id: 'fax', tabindex: -1, autocomplete: 'off', oninput: (e) => { now.details.fax = e.target.value } })),
    h('label', { class: 'tick' }, h('input', { type: 'checkbox', id: 'consent', required: true }),
      h('span', {}, `${info.company} may use these details to answer my request.`)),
    h('button', { class: 'main', id: 'send', 'aria-disabled': now.busy }, now.busy ? 'Sending…' : 'Send the request'),
    h('button', { type: 'button', onclick: () => go(1) }, 'Back'))
}

function send(event) {
  event.preventDefault()
  during(async () => {
    const body = { ...now.details, products: [...now.wanted], consent: true }
    if (now.place) {
      body.place = { label: now.place.label, match: now.place.match, lon: now.place.lon, lat: now.place.lat }
      body.building = now.corners ? { building_id: null, corners: now.corners }
        : now.picked ? { building_id: now.picked } : { building_id: null, ...now.spot }
    }
    const form = new FormData()
    form.append('data', JSON.stringify(body))
    if (now.file) form.append('file', now.file)
    now.link = (await ask(mine ? '/api/my/requests' : `${root}/requests`, { method: 'POST', body: form })).follow_url
    if (mine) return parent.postMessage({ requestSent: true }, location.origin)
    now.step = 3
  }, 'Sending…')
}

const thanks = () => h('div', { class: 'side alone' }, title('Thank you'),
  h('p', {}, `${info.company} received your request. We sent you an email with a link where you can see how it goes.`),
  h('p', {}, h('a', { href: now.link, target: '_blank', rel: 'noreferrer' }, 'Open your request')),
  h('p', { class: 'small' }, 'Whoever has this link can see the request.'))

// --- the page --------------------------------------------------------------------------

const title = (words) => h('h2', { tabindex: -1, id: 'title' }, words)
const problem = () => now.error && h('p', { class: 'error', role: 'alert' }, now.error)

function draw(newStep) {
  const focused = document.activeElement && document.activeElement.id
  const steps = h('ol', { class: 'steps', 'aria-label': 'Steps' }, STEPS.map((words, i) =>
    h('li', { class: i <= now.step ? 'on' : '', 'aria-current': i === now.step ? 'step' : null }, h('i', { 'aria-hidden': 'true' }, `${i + 1}`), words,
      i < now.step && h('span', { class: 'hidden' }, ', done'))))
  const card = h('div', { class: 'card' }, [whereStep, buildingStep, detailsStep, thanks][now.step]())
  main.replaceChildren(...(mine ? [] : [h('h1', {}, 'Get your roof measured')]), steps, card)
  const back = document.getElementById(newStep ? 'title' : focused)
  if (back) back.focus({ preventScroll: !newStep })
}

function dress() {
  document.title = `${info.company}: get your roof measured`
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(info.colour.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  const light = 0.2126 * r + 0.7152 * g + 0.0722 * b
  document.documentElement.style.setProperty('--brand', info.colour)
  document.documentElement.style.setProperty('--on-brand', light > 0.18 ? '#1b1d1a' : '#ffffff')
  document.body.classList.toggle('mine', mine)
  if (mine) return top_.remove()  // the app around it shows the company
  top_.append(info.logo ? h('img', { src: `${root}/logo`, alt: info.company }) : h('b', {}, info.company),
    info.contact ? h('span', {}, info.contact) : '')
}

try {
  info = await ask(mine ? '/api/my/form' : `${root}/info`)
  if (info.offers.length === 1 || info.offers.some((o) => o.product === 'roof'))
    now.wanted.add(info.offers.length === 1 ? info.offers[0].product : 'roof')
  dress()
  draw(false)
} catch (problem) {
  main.replaceChildren(h('p', { class: 'error', role: 'alert' }, problem.message))
}

// Tell the website around this form how tall it is.
if (parent !== window) {
  new ResizeObserver(() => parent.postMessage({ formHeight: document.body.scrollHeight }, '*')).observe(document.body)
}
