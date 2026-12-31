'use strict';

(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(require('./copy.js'));
  else root.BedrockFlow = factory(root.BedrockCopy);
})(typeof self !== 'undefined' ? self : this, function (COPY) {
  const ALERT_ROWS = Object.freeze(Object.keys(COPY.ROWS).filter((row) => COPY.ROWS[row].alertTitle !== COPY.NONE));
  const REQUIRED_PERMISSIONS = Object.freeze(['startups:StartBenefitRedemption', 'startups:GetBenefitRedemption', 'startups:ListBenefitRedemptions']);
  const REQUIRED_PERMISSIONS_TEXT = `${REQUIRED_PERMISSIONS.slice(0, -1).join(', ')} and ${REQUIRED_PERMISSIONS[REQUIRED_PERMISSIONS.length - 1]}`;

  function chipFor(row) {
    if (!row) return COPY.CHIP.none;
    const n = parseInt(row, 10);
    if (n >= 6 && n <= 9) return COPY.CHIP.inReview;
    if (n === 10 || n === 11) return COPY.CHIP.approved;
    if (n === 13 || n === 15 || n === 3) return COPY.CHIP.closed;
    return COPY.CHIP.notApproved;
  }

  function formatDate(ms) {
    return new Date(ms).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' });
  }

  function fill(text, vars) {
    return text.replace(/\{(\w+(?: \w+)?)\}/g, (match, key) => (vars[key] === undefined ? match : vars[key]));
  }

  function messageFor(row, vars, options) {
    const o = options || {};
    let text = COPY.ROWS[row].message;
    if (row === '10') text = text.replace(/ \(Standard only: (.+)\)$/, o.level === 'standard' ? ' $1' : '');
    return fill(text.replace(/(?: \[[^\]]+\])+$/, ''), vars || {});
  }

  function buttonsFor(row) {
    const match = COPY.ROWS[row].message.match(/(?:\[[^\]]+\] ?)+$/);
    return match ? match[0].match(/\[([^\]]+)\]/g).map((b) => b.slice(1, -1)) : [];
  }

  function varsFor(row, state) {
    const r = state.request;
    const vars = { accountId: state.accountId };
    if (row === '2') {
      vars['chosen models'] = COPY.CHOSEN_MODELS[state.level];
    } else if (r) {
      vars['chosen models'] = COPY.CHOSEN_MODELS[r.level];
      vars.submitted = formatDate(r.submittedAt);
      vars.status = chipFor(r.row);
    }
    return vars;
  }

  function textFor(row, state) {
    const level = row === '2' ? state.level : state.request && state.request.level;
    return messageFor(row, varsFor(row, state), { level });
  }

  return Object.freeze({
    ALERT_ROWS, REQUIRED_PERMISSIONS, REQUIRED_PERMISSIONS_TEXT, chipFor, formatDate, messageFor, buttonsFor, varsFor, textFor,
  });
});
