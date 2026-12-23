const crypto = require('crypto');

// Booking lists hold customer names and contacts, so they never answer without
// the shared APP_API_KEY. If the key isn't configured the endpoint stays closed.
module.exports = function requireApiKey(req, res) {
  const expected = process.env.APP_API_KEY;
  const provided = req.headers['x-app-api-key'];
  if (!expected || typeof provided !== 'string') {
    res.status(401).json({ error: 'Unauthorized' });
    return false;
  }
  const a = crypto.createHash('sha256').update(provided).digest();
  const b = crypto.createHash('sha256').update(expected).digest();
  if (!crypto.timingSafeEqual(a, b)) {
    res.status(401).json({ error: 'Unauthorized' });
    return false;
  }
  return true;
};
