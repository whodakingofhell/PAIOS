const DEFAULT_ORIGIN = 'https://appointment-backend-one.vercel.app';

function allowedOrigins() {
  const origins = [DEFAULT_ORIGIN];
  const extra = process.env.ALLOWED_ORIGIN;
  if (!extra) return origins;
  for (const part of extra.split(',')) {
    const origin = part.trim();
    if (origin && !origins.includes(origin)) origins.push(origin);
  }
  return origins;
}

function requestOrigin(req) {
  const headers = (req && req.headers) || {};
  const origin = headers.origin || headers.Origin;
  return typeof origin === 'string' ? origin : '';
}

// Echo the request Origin only when it is on the allowlist. Always vary on
// Origin so caches do not reuse a response meant for a different caller.
function applyCors(req, res) {
  res.setHeader('Vary', 'Origin');
  const origin = requestOrigin(req);
  if (origin && allowedOrigins().includes(origin)) {
    res.setHeader('Access-Control-Allow-Origin', origin);
  }
}

module.exports = { applyCors, allowedOrigins };
