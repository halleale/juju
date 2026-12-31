# Odds API monthly quota rollover

The collector uses an explicit reconciled UTC billing period. It does not
assume a new month means the allowance has reset. The Odds API documents
[its monthly reset](https://the-odds-api.com/manage/faqs.html) and
[zero-cost sports endpoint plus usage headers](https://the-odds-api.com/liveapi/guides/v4/).

The standalone worker may move an already enabled, reconciled 20,000-credit
control row to the immediately adjacent UTC month only if:

- The old period ended exactly on that month's first day at 00:00 UTC.
  An initial partial month is supported. Other billing periods, an
  unobserved intervening month, missing control, disabled control, or a changed
  plan require an operator.
- No provider claims are pending. The exclusive worker lock, provider
  advisory transaction lock, and control row lock must all be held.
- A fresh HTTPS, noncached `/v4/sports/` response is dated within the new
  period and within the one-second HTTP Date precision of the worker's request/receipt time. Its last debit is zero,
  used plus remaining is exactly 20,000, and used is strictly less than the
  old reconciled count. Equal or increased usage is not proof of a reset.
- The unchanged old control row is updated to the observed count, **not
  assumed zero**, and the next explicit UTC month. The same transaction
  appends a `provider-quota-rollover` snapshot with the prior period and
  expected count, observed used/remaining/debit, provider Date and status.

Old provider claims, usage records, reconciliation history, and existing
daily/monthly caps are never changed by rollover. The 500-credit
provider reserve still applies. The next regular status check must match
the newly verified baseline before any normal charge is initiated.

## Failure handling

No paid calls are initiated when reset evidence is missing, stale, unverified,
or ambiguous. Subsequent scheduled cycles can retry the documented free
status endpoint. A nonzero debit from the free endpoint instead records a
pending zero-reservation rollover claim so collection remains held across
restarts until an operator reconciles it. A request will not begin within
30 seconds of the old boundary. If its status/paid exchange crosses the
boundary, its claim remains pending rather than guessing which period was
charged.

A worker receipt reporting a quota rollover hold is not a successful odds
refresh. Inspect the reason and latest append-only rollover evidence.
For a read-only check in the private schema, inspect the provider control
period and quota, pending claim count, and the latest
`provider-quota-rollover` snapshot (provider and time are indexed).
Operator reconciliation should use a fresh independently verified provider
balance and explicit billing period; do not delete claims or set the baseline
to zero merely because the calendar changed. No key is recorded by these
checks. Never send production credentials to tests.
