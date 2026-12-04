'use strict';

(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.BedrockRedemptions = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const MIN = 60 * 1000;
  const DAY = 24 * 60 * MIN;

  const LIMITS = Object.freeze({ receivedMs: 1 * MIN, nudgeMs: 30 * MIN, reminderMs: 7 * DAY, staleMs: 11 * DAY });

  const STATUSES = Object.freeze({ PENDING: 'pending', APPROVED: 'approved', REJECTED: 'rejected' });

  const LEVELS = Object.freeze({ STANDARD_ACCESS: 'standard', FULL_ACCESS: 'all' });

  const APPROVED_ROWS = Object.freeze({ BENEFIT_REDEEMED: '10', BENEFIT_PREVIOUSLY_REDEEMED: '11' });

  const REJECTED_ROWS = Object.freeze({ NOT_APPROVED: '12', IDENTITY_VERIFICATION_FAILED: '13', PARTITION_NOT_SUPPORTED: '14', BENEFIT_UNAVAILABLE: '3' });

  const DUPLICATE = 'ANOTHER_REVIEW_IN_PROGRESS';

  class ShapeError extends Error {}

  function toMs(value) {
    if (value instanceof Date) return value.getTime();
    if (typeof value === 'string') return Date.parse(value);
    if (typeof value !== 'number' || !Number.isFinite(value)) return NaN;
    return value > 1e11 ? Math.round(value) : Math.round(value * 1000);
  }

  function normalize(item) {
    if (!item || typeof item !== 'object') throw new ShapeError('Not a request');
    const id = item.id !== undefined ? item.id : item.benefitRedemptionId;
    const createdAt = toMs(item.createdAt);
    const updatedAt = item.updatedAt === undefined || item.updatedAt === null ? createdAt : toMs(item.updatedAt);
    if (typeof id !== 'string' || !id || !STATUSES[item.status] || !Number.isFinite(createdAt) || !Number.isFinite(updatedAt)) throw new ShapeError('Not a request');
    let reason = null;
    if (item.statusDetails !== undefined && item.statusDetails !== null) {
      const details = item.statusDetails[STATUSES[item.status]];
      reason = details && typeof details.reason === 'string' ? details.reason : null;
      if (!reason) throw new ShapeError('The status has no reason');
    }
    const asked = item.request && item.request.increasedBedrockAccess;
    const level = asked && LEVELS[asked.accessLevel] ? LEVELS[asked.accessLevel] : null;
    return { id, status: item.status, reason, level, createdAt, updatedAt };
  }

  const isOpen = (r) => r.status === 'PENDING';

  const isStale = (r, now) => isOpen(r) && now - r.createdAt >= LIMITS.staleMs;
  const isLive = (r, now) => isOpen(r) && !isStale(r, now);
  const isDuplicate = (r) => r.status === 'REJECTED' && r.reason === DUPLICATE;

  function openRow(createdAt, now) {
    const age = now - createdAt;
    if (age >= LIMITS.reminderMs) return '9';
    if (age >= LIMITS.nudgeMs) return '8';
    return age >= LIMITS.receivedMs ? '7' : '6';
  }

  function view(r, now) {
    const base = { id: r.id, level: r.level, submittedAt: r.createdAt };
    if (isOpen(r)) {
      if (isStale(r, now)) return Object.assign(base, { row: '15', open: false, resolvedAt: r.createdAt + LIMITS.staleMs });
      return Object.assign(base, { row: openRow(r.createdAt, now), open: true });
    }
    if (isDuplicate(r)) return null;
    const row = (r.status === 'APPROVED' ? APPROVED_ROWS : REJECTED_ROWS)[r.reason];
    if (!row) throw new ShapeError('A reason this version does not know');
    if (r.status === 'APPROVED') {
      if (!base.level) throw new ShapeError('An approval with no access level');
    }
    return Object.assign(base, { row, open: false, resolvedAt: r.updatedAt });
  }

  function candidates(requests, now) {
    const byCreated = (a, b) => a.createdAt - b.createdAt || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
    const live = requests.filter((r) => isLive(r, now)).sort(byCreated);
    const rest = requests.filter((r) => !isLive(r, now)).sort((a, b) => byCreated(b, a));
    return [...live, ...rest];
  }

  function standIn(duplicate, now) {
    return view({ id: duplicate.id, status: 'PENDING', reason: 'IN_REVIEW', level: duplicate.level, createdAt: duplicate.createdAt, updatedAt: duplicate.createdAt }, now);
  }

  function choose(requests, now) {
    const ordered = candidates(requests, now);
    for (const r of ordered) {
      const shown = view(r, now);
      if (shown) return shown;
    }
    return ordered.length ? standIn(ordered[0], now) : null;
  }

  return Object.freeze({ LIMITS, LEVELS, DUPLICATE, ShapeError, toMs, normalize, isOpen, isStale, isLive, isDuplicate, view, candidates, standIn, choose });
});
