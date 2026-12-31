/** Shown after coming back from the payment page, until the provider confirms. */
export function WaitForPayment({ late, onNotPaid }: { late: boolean; onNotPaid: () => void }) {
  return (
    <div className="advice stack">
      <p role="status">
        <strong>Waiting for the confirmation of your payment.</strong>{' '}
        {late
          ? 'This takes longer than usual. You can close this page: the payment is counted as soon as it is confirmed.'
          : 'This usually takes a few seconds. The page changes by itself.'}
      </p>
      <button type="button" className="link" onClick={onNotPaid}>I have not paid</button>
    </div>
  )
}
