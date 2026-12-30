// Puts the request form where this script stands on a company's website.
(() => {
  const me = document.currentScript
  const key = me && me.dataset.key
  if (!key) return
  const address = new URL(`${encodeURIComponent(key)}/form`, me.src)
  const frame = document.createElement('iframe')
  frame.src = address.href
  frame.title = 'Request a roof measurement'
  frame.style.cssText = 'width:100%;border:0;height:640px;display:block'
  me.after(frame)
  addEventListener('message', (event) => {
    if (event.source !== frame.contentWindow || event.origin !== address.origin) return
    const height = Number(event.data && event.data.formHeight)
    if (height > 0) frame.style.height = `${Math.min(Math.ceil(height), 6000)}px`
  })
})()
