/** Verify a Grok Build viewer using the generated helper. Reads JSON headers from stdin. */
import { Buffer } from 'node:buffer';
import { getIdentity } from '../cursor/identity.ts';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const headers = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}');
const identity = await getIdentity({ headers });
const safe = identity.verified
  ? {
      verified: true,
      sub: identity.sub,
      email: identity.email,
      name: identity.name,
      kind: identity.kind,
      appVisibility: identity.appVisibility,
      simulated: identity.simulated === true,
      stage: identity.stage || null,
    }
  : { verified: false, reason: identity.reason || 'missing_header' };
process.stdout.write(JSON.stringify(safe));
