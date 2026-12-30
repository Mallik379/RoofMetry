// Fills in the request form in a real browser, for tests/test_api26.py.
//   node visit_form.cjs <playwright-core> <port of the app> <port of the websites> <folder>
const [, , library, app, sites, folder] = process.argv
const { chromium } = require(library)

;(async () => {
  const browser = await chromium.launch({
    channel: 'chrome',
    args: [`--host-resolver-rules=MAP forms.example:80 127.0.0.1:${app}, MAP *.example:80 127.0.0.1:${sites}`],
  })
  const out = { errors: [] }
  const open = async (url, width = 1200) => {
    const page = await browser.newPage({ viewport: { width, height: 900 } })
    page.setDefaultTimeout(20000)
    page.on('pageerror', (e) => out.errors.push(String(e)))
    await page.goto(url)
    return page
  }

  // A website that is not registered: the browser refuses to show the form.
  const evil = await open('http://evil.example/')
  await evil.waitForSelector('iframe')
  await evil.waitForTimeout(1500)
  const inner = await (await evil.$('iframe')).contentFrame()
  out.evil = await inner.locator('input').count().catch(() => 0)
  out.evilAddress = inner.url()

  // The company's own website, on a phone.
  const page = await open('http://www.alder.example/', 320)
  const form = page.frameLocator('iframe')
  await form.getByLabel('Address', { exact: true }).fill('12 E Sample St, Lexington, KY')
  await form.getByLabel('Address', { exact: true }).press('Enter')
  await form.getByRole('heading', { name: 'Is this your building?' }).waitFor()
  await form.locator('image').waitFor()
  await page.screenshot({ path: `${folder}/form-2.png`, fullPage: true })
  await form.getByRole('button', { name: 'The outline is not right' }).click()
  const corner = form.getByRole('button', { name: /^Corner 1\./ })
  await corner.focus()
  for (let i = 0; i < 5; i++) await corner.press('ArrowLeft')
  // And with a finger, or a mouse.
  const third = form.getByRole('button', { name: /^Corner 3\./ })
  const before = await third.getAttribute('cx')
  await third.scrollIntoViewIfNeeded()
  const box = await third.boundingBox()
  out.handle = box.width
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width / 2 + 20, box.y + box.height / 2 + 10, { steps: 4 })
  await page.mouse.up()
  out.dragged = (await third.getAttribute('cx')) - before
  await page.screenshot({ path: `${folder}/form-3.png`, fullPage: true })
  await form.getByLabel('Gutters').check()
  out.total = await form.locator('.total').innerText()
  await form.getByRole('button', { name: 'Next, your details' }).click()
  await form.getByLabel('Name').fill('Kim Private')
  await form.getByLabel('Email').fill('kim@example.com')
  await form.getByLabel(/may use these details/).check()
  const frame = await (await page.$('iframe')).contentFrame()
  out.wide = await frame.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  await page.screenshot({ path: `${folder}/form-4.png`, fullPage: true })
  await form.getByRole('button', { name: 'Send the request' }).click()
  await form.getByRole('heading', { name: 'Thank you' }).waitFor()
  out.link = await form.getByRole('link', { name: 'Open your request' }).getAttribute('href')
  out.height = await page.locator('iframe').evaluate((f) => f.offsetHeight)

  // The page for companies without a website, with a drawing.
  const own = await open('http://forms.example/r/alder-roofing')
  await own.getByLabel(/PDF, DXF or picture/).setInputFiles(`${folder}/plan.pdf`)
  await own.getByRole('heading', { name: 'Your file' }).waitFor()
  out.drawingTotal = await own.locator('.total').innerText()
  await own.screenshot({ path: `${folder}/form-5.png` })
  await own.getByRole('button', { name: 'Next, your details' }).click()
  await own.getByLabel('Name').fill('Lee')
  await own.getByLabel('Email').fill('lee@example.com')
  await own.getByLabel(/may use these details/).check()
  await own.getByRole('button', { name: 'Send the request' }).click()
  await own.getByRole('heading', { name: 'Thank you' }).waitFor()
  await browser.close()
  console.log(JSON.stringify(out))
})().catch((error) => { console.error(error); process.exit(1) })
