'use strict';

(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(require('./copy.js'), require('./flow-core.js'));
  else root.BedrockChat = factory(root.BedrockCopy, root.BedrockFlow);
})(typeof self !== 'undefined' ? self : this, function (COPY, FLOW) {

  const BUTTONS = /((?: ?\[[^\]]+\])+)$/;
  const ONE_ACCOUNT = / \(The list ends with "([^"]+)"\. One account: "(.+)"((?: \[[^\]]+\])+)\)$/;
  const SSO_USE = / \(Used in place of [^()]+\)$/;
  const EXPIRED = / \(If the session expired: "(.+?)"\)/;
  const NEW_PROFILE = / \(For an account that isn't listed, when this machine already has a default profile: the command is (.+?), and after "(.+?)" add: "(.+?)" \{profile\} is ([\w-]+), or \4-(\d+) and so on if that name is taken\.\)$/;
  const LOGIN_STEP = ' run aws login in ';
  const PROFILE_LIST = /^(.+?) \{one line per profile, alphabetical: "([^"]+)", "([^"]+)", "([^"]+)" or "([^"]+)"\}, then "([^"]+)"\. (Checking [^.]+\.) (.+?) \(When no account is signed in, it starts: "([^"]+)"\. With (\d+) choices or fewer, they're buttons and the list isn't numbered, so it ends with "([^"]+)"\. The sentence about checking appears only when a profile isn't checked yet\.\)$/;
  const CLAUDE_CODE_TIP = / \(In Claude Code, add: "(.+?)"\)/;
  const CHOICES = /\{([^{}]+\|[^{}]+)\}/g;
  const NO_INSTALLER = / \(If the installer can't open, or on Linux: "(.+)"\)$/;
  const NODE_REPLIES = / \(After yes: "(.+)" If they decline: "(.+)"\)$/;

  function matchOrThrow(text, pattern, what) {
    const match = text.match(pattern);
    if (!match) throw new Error(`${what} changed shape; update chat.js to match the product copy`);
    return match;
  }

  function buttonLabels(text) {
    return text.match(/\[([^\]]+)\]/g).map((b) => b.slice(1, -1));
  }

  function pick(text, index) {
    return text.replace(CHOICES, (match, alternatives) => alternatives.split(' | ')[index]);
  }

  const oneAccount = matchOrThrow(COPY.ROWS['1a'].message, ONE_ACCOUNT, "Row 1a's one-account text");
  const cliButtons = buttonLabels(matchOrThrow(COPY.ROWS['1b'].message, BUTTONS, "Row 1b's buttons")[1]);
  const [, listEnd, oneQuestion, oneButtons] = oneAccount;

  const nodeReplies = matchOrThrow(COPY.ROWS['1f'].message, NODE_REPLIES, "Row 1f's after-yes and decline text");
  const nodeQuestion = COPY.ROWS['1f'].message.slice(0, nodeReplies.index);
  const nodeButtons = buttonLabels(matchOrThrow(nodeQuestion, BUTTONS, "Row 1f's buttons")[1]);
  if (nodeButtons.length !== 2 || (nodeQuestion.match(CHOICES) || []).length !== 1) {
    throw new Error('Row 1f no longer has two buttons and one {missing | old} choice; update chat.js to match the product copy');
  }
  if (buttonLabels(oneButtons).length !== 2 || buttonLabels(oneButtons)[1] !== listEnd || cliButtons.length !== 2 || (cliButtons[0].match(CHOICES) || []).length !== 1) {
    throw new Error('Rows 1a and 1b no longer have two buttons each, with one {install | update} choice; update chat.js to match the product copy');
  }

  const row1 = COPY.ROWS['1'].message;
  const row1Expired = matchOrThrow(row1, EXPIRED, "Row 1's expired-session text");
  const row1Tip = matchOrThrow(row1, CLAUDE_CODE_TIP, "Row 1's Claude Code line");
  const row1New = matchOrThrow(row1, NEW_PROFILE, "Row 1's text for an account that isn't listed");
  const [, newCommand, newAfter, newSentence, newBase, newFirst] = row1New;
  const row1Text = row1.slice(0, Math.min(row1Tip.index, row1Expired.index, row1New.index));
  if (!newCommand.includes('{profile}') || !newSentence.includes('{profile}') || row1Text.split(` ${newAfter} `).length !== 2
    || [row1Text, row1Expired[1]].some((t) => t.split(LOGIN_STEP).length !== 2)) {
    throw new Error("Row 1's new-profile text no longer fits its sign-in step; update chat.js to match the product copy");
  }

  const list = matchOrThrow(COPY.ROWS['1g'].message, PROFILE_LIST, 'Row 1g');

  const LIST = Object.freeze({
    intro: list[1], signedOut: list[2], knownNotChecked: list[3], notChecked: list[4], couldntSignIn: list[5], newSignIn: list[6],
    checking: list[7], numberedQuestion: list[8], noAccountIntro: list[9], maxButtons: Number(list[10]), question: list[11],
  });
  if (!LIST.numberedQuestion.startsWith(`${LIST.question} `) || ![LIST.signedOut, LIST.knownNotChecked, LIST.notChecked, LIST.couldntSignIn].every((t) => t.startsWith('{profile}: '))
    || ![LIST.signedOut, LIST.knownNotChecked].every((t) => t.includes('{account ID}')) || [LIST.notChecked, LIST.couldntSignIn].some((t) => t.includes('{account ID}'))) {
    throw new Error("Row 1g's lines changed shape; update chat.js to match the product copy");
  }

  const checkedButtons = matchOrThrow(COPY.ROWS['1h'].message, BUTTONS, "Row 1h's buttons");
  const checkedLabels = buttonLabels(checkedButtons[1]);
  if (checkedLabels.length !== 2 || !COPY.ROWS['1i'].message.includes('{profile}')) throw new Error('Rows 1h and 1i changed shape; update chat.js to match the product copy');

  if (COPY.NAMED_ACCOUNT.question.split('{accountId}').length !== 2) {
    throw new Error('The named-account question no longer has one {accountId}; update chat.js to match the product copy');
  }

  const SUPPORT = COPY.SUPPORT;
  const SUPPORT_PHRASE = `contact ${SUPPORT.text}`;
  const supportButtons = SUPPORT.rows.map((row) => {
    const followUp = COPY.ROWS[row].chat;
    const buttons = matchOrThrow(followUp, BUTTONS, `Row ${row}'s chat follow-up buttons`);
    const labels = buttonLabels(buttons[1]);
    if (followUp.slice(0, buttons.index) !== SUPPORT.question || labels.length !== 2 || labels[0] !== SUPPORT.yes || labels[1] !== SUPPORT.no) {
      throw new Error(`Row ${row}'s chat follow-up is no longer the AWS Support offer; update chat.js to match the product copy`);
    }
    if (COPY.ROWS[row].message.split(SUPPORT_PHRASE).length !== 2) {
      throw new Error(`Row ${row} no longer says "${SUPPORT_PHRASE}" once; update chat.js to match the product copy`);
    }
    return labels;
  })[0];

  const UC = COPY.CLAUDE_USE_CASE;

  const USER_VALUES = Object.freeze(['0', '1', '2']);
  const INDUSTRY_VALUES = Object.freeze(['Agriculture', 'CustomerService', 'Education', 'Energy', 'FinancialServices', 'Gaming', 'Government', 'HealthCare',
    'HumanResources', 'Legal', 'Manufacturing', 'MarketingAdvertising', 'MediaAndEntertainment', 'PoliticalCampaigns', 'Retail', 'Sales', 'Software as a Service', 'Other']);
  const OTHER = INDUSTRY_VALUES.indexOf('Other');
  if (UC.userChoices.length !== USER_VALUES.length || UC.industryChoices.length !== INDUSTRY_VALUES.length || UC.industryChoices[OTHER] !== 'Other'
    || UC.lines.length !== 5 || UC.tooLong.split('{max}').length !== 2 || [UC.confirm, UC.done].some((t) => t.split('{accountId}').length !== 2)) {
    throw new Error('The Claude use case copy changed shape; update chat.js to match the product copy');
  }

  const USE_CASE_FIELDS = Object.freeze({
    company: Object.freeze({ form: 'companyName', min: 1, max: 128, line: 0 }),
    website: Object.freeze({ form: 'companyWebsite', min: 2, max: 128, line: 1 }),
    users: Object.freeze({ form: 'intendedUsers', choices: UC.userChoices, values: USER_VALUES, line: 2 }),
    industry: Object.freeze({ form: 'industryOption', choices: UC.industryChoices, values: INDUSTRY_VALUES, line: 3 }),
    otherIndustry: Object.freeze({ form: 'otherIndustryOption', min: 1, max: 128 }),
    useCases: Object.freeze({ form: 'useCases', min: 1, max: 8192, line: 4 }),
  });

  const USE_CASE_ORDER = Object.freeze(['company', 'website', 'users', 'industry', 'otherIndustry', 'useCases']);

  const CHANGE_FIELDS = Object.freeze(USE_CASE_ORDER.filter((f) => USE_CASE_FIELDS[f].line !== undefined));
  const MARKETPLACE_PERMISSIONS = Object.freeze(COPY.MARKETPLACE.text.match(/aws-marketplace:\w+/g) || []);
  if (MARKETPLACE_PERMISSIONS.length !== 3) throw new Error('The Marketplace permission text no longer names three permissions; update chat.js to match the product copy');

  const USE_CASE_PERMISSIONS = Object.freeze(COPY.USE_CASE_PERMISSION.text.match(/bedrock:\w+/g) || []);
  if (USE_CASE_PERMISSIONS.length !== 3) throw new Error('The Claude use case permissions text no longer names three permissions; update chat.js to match the product copy');
  const MODEL_CALL_PERMISSIONS = Object.freeze(COPY.MODEL_CALL.text.match(/bedrock:\w+/g) || []);
  if (MODEL_CALL_PERMISSIONS.length !== 2) throw new Error('The model call permission text no longer names two permissions; update chat.js to match the product copy');

  const PERMISSION_KINDS = Object.freeze({
    request: () => FLOW.REQUIRED_PERMISSIONS,
    marketplace: () => MARKETPLACE_PERMISSIONS,
    'use-case': () => USE_CASE_PERMISSIONS,
    'model-call': () => MODEL_CALL_PERMISSIONS,
  });
  function permissionsFor(kind) {
    if (!PERMISSION_KINDS[kind]) throw new Error(`Unknown kind of permission "${kind}"`);
    return [...PERMISSION_KINDS[kind]()];
  }

  function policyStatement(kind, accountId) {
    const actions = permissionsFor(kind);
    const resource = kind === 'model-call' ? ['arn:aws:bedrock:*::foundation-model/*', `arn:aws:bedrock:*:${accountId}:inference-profile/*`] : '*';
    return { Effect: 'Allow', Action: actions.length === 1 ? actions[0] : actions, Resource: resource };
  }

  const listAnd = (items) => (items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`);

  const OTHER_KINDS = Object.freeze({ request: [], marketplace: ['model-call', 'use-case'], 'use-case': ['model-call', 'marketplace'], 'model-call': ['marketplace', 'use-case'] });
  function otherKinds(kind) {
    permissionsFor(kind);
    return [...OTHER_KINDS[kind]];
  }

  function adminTarget(who, arn) {
    const T = COPY.ADMIN_MESSAGE.targets;
    const name = { identity_center: who.permissionSet, role: who.role, iam_user: who.user }[who.kind];
    return name ? fillOnce(T[who.kind], '{name}', name) : fillOnce(T.unknown, '{arn}', arn);
  }

  function adminMessage(kind, { who, accountId, arn }, all) {
    const M = COPY.ADMIN_MESSAGE;
    const named = listAnd(permissionsFor(kind));
    if (!M.purposes[kind]) throw new Error(`The admin message has no purpose for "${kind}"; update copy.js to match the product copy`);
    if (who.kind === 'root') return fillOnce(fillOnce(fillOnce(M.root, '{accountId}', accountId), '{permissions}', named), '{purpose}', M.purposes[kind]);
    const start = (text) => fillOnce(fillOnce(text, '{target}', adminTarget(who, arn)), '{accountId}', accountId);
    const json = (value) => JSON.stringify(value, null, 2);
    if (!all || !otherKinds(kind).length) {
      return `${fillOnce(fillOnce(start(M.one), '{permissions}', named), '{purpose}', M.purposes[kind])}\n\n${json(policyStatement(kind, accountId))}`;
    }
    const kinds = [kind, ...otherKinds(kind)];
    const lines = kinds.map((k) => `- ${listAnd(permissionsFor(k))}: ${M.reasons[k]}`);
    return `${start(M.all)}\n\n${lines.join('\n')}\n\n${M.allStatements}\n\n${json(kinds.map((k) => policyStatement(k, accountId)))}`;
  }

  function blockedAdminMessage({ accountId, arn }, deny, limited) {
    const approved = limited || (deny && deny.limit) ? COPY.ADMIN_MESSAGE.limited : COPY.ADMIN_MESSAGE.blocked;
    const text = fillOnce(fillOnce(approved, '{accountId}', accountId), '{arn}', arn);
    if (!deny) return text;
    const resource = deny.resource || (deny.region ? `Amazon Bedrock in ${deny.region}` : 'Amazon Bedrock');
    return fillOnce(fillOnce(fillOnce(text, '[policy]', deny.policy), '[action]', deny.action), '[resource]', resource);
  }

  const [submit, cancel] = FLOW.buttonsFor('2');
  const [useAccount, otherAccount] = buttonLabels(oneButtons);
  const OPTIONS = Object.freeze({
    useAccount,
    otherAccount,
    install: pick(cliButtons[0], 0),
    update: pick(cliButtons[0], 1),
    yes: 'Yes',
    done: "It's done",
    no: cliButtons[1],
    levels: Object.freeze([COPY.ACCESS_LEVEL.standard, COPY.ACCESS_LEVEL.all]),
    submit,
    cancel,
    tryAgain: FLOW.buttonsFor('4')[0],
    startNew: FLOW.buttonsFor('13')[0],
    checkYes: COPY.CHECK_BACK.yes,
    checkNo: COPY.CHECK_BACK.no,
    openNodeInstaller: nodeButtons[0],
    noNode: nodeButtons[1],
    namedYes: COPY.NAMED_ACCOUNT.yes,
    namedOther: COPY.NAMED_ACCOUNT.other,
    openSupport: supportButtons[0],
    noSupport: supportButtons[1],
    newSignIn: LIST.newSignIn,
    profileYes: checkedLabels[0],
    profileOther: checkedLabels[1],
    useCaseYes: UC.yes,
    useCaseSkip: UC.skip,
    useCaseSubmit: UC.submit,
    useCaseChange: UC.change,
    useCaseRetry: UC.retry,
    useCaseLines: UC.lines,
    marketplaceYes: COPY.MARKETPLACE.yes,
    marketplaceNo: COPY.MARKETPLACE.no,
    openPayment: COPY.PAYMENT.yes,
    noPayment: COPY.PAYMENT.no,
  });

  function nodeChat(variant) {
    return pick(nodeQuestion.replace(BUTTONS, ''), variant === 'old' ? 1 : 0);
  }

  function nodeOpenedChat() {
    return nodeReplies[1];
  }

  function nodeDeclinedChat() {
    return nodeReplies[2];
  }

  function introChat() {
    return COPY.CHAT_INTRO;
  }

  function namedChat(accountId) {
    return fillOnce(COPY.NAMED_ACCOUNT.question, '{accountId}', accountId);
  }

  function driftChat() {
    return COPY.NAMED_ACCOUNT.drift;
  }

  function ssoChat(profile) {
    return fillOnce(COPY.ROWS['1c'].message.replace(matchOrThrow(COPY.ROWS['1c'].message, SSO_USE, 'Row 1c')[0], ''), '{profile}', profile);
  }

  function commandArg(value) {
    return /^[\w.@-]+$/.test(value) ? value : `"${String(value).replace(/(["\\$`])/g, '\\$1')}"`;
  }

  function loginCommand(profile) {
    return profile && profile !== 'default' ? fillOnce(newCommand, '{profile}', commandArg(profile)) : 'aws login';
  }

  function newProfileName(taken, defaultExists) {
    if (!defaultExists) return null;
    if (!taken.has(newBase)) return newBase;
    for (let n = Number(newFirst); ; n++) if (!taken.has(`${newBase}-${n}`)) return `${newBase}-${n}`;
  }

  function signInChat(expired, ssoProfile, options = {}) {
    const text = expired ? row1Expired[1] : row1Text;
    if (ssoProfile) {
      const step = [' To sign in, run aws login', ' To sign in again, run aws login'].map((s) => text.indexOf(s)).find((i) => i >= 0);
      if (step === undefined) throw new Error("Row 1 no longer has its aws login step; update chat.js to match the product copy");
      return `${text.slice(0, step)} ${ssoChat(ssoProfile)}`;
    }
    const profile = options.newProfile || options.loginProfile;
    if (!profile || (!options.newProfile && profile === 'default')) return text;
    const withCommand = text.replace(LOGIN_STEP, () => ` run ${loginCommand(profile)} in `);
    if (!options.newProfile) return withCommand;
    if (expired) throw new Error('A new profile is only for signing in, not for an expired session');
    return withCommand.replace(` ${newAfter} `, () => ` ${newAfter} ${fillOnce(newSentence, '{profile}', profile)} `);
  }

  function claudeCodeTip(command) {
    return fillOnce(matchOrThrow(COPY.ROWS['1'].message, CLAUDE_CODE_TIP, "Row 1's Claude Code line")[1], '{command}', command);
  }

  function cantContinueChat() {
    return COPY.ROWS['1d'].message;
  }

  function installerChat(command) {
    const row = COPY.ROWS['1e'].message;
    const variant = matchOrThrow(row, NO_INSTALLER, "Row 1e's command text");
    return command ? fillOnce(variant[1], '{command}', command) : row.slice(0, variant.index);
  }

  function permissionChat(permissions = FLOW.REQUIRED_PERMISSIONS_TEXT) {
    return `${fillOnce(COPY.PERMISSION.text, '{permissions}', permissions)}\n\n${COPY.PERMISSION.chatOffer}`;
  }

  function checkBackQuestion() {
    return COPY.CHECK_BACK.question;
  }

  function checkBackDeclined() {
    return COPY.CHECK_BACK.declined;
  }

  function updateRequiredChat() {
    return COPY.UPDATE_REQUIRED;
  }

  function couldntCheckChat(starting) {
    return starting ? COPY.COULDNT_CHECK.start : COPY.COULDNT_CHECK.status;
  }

  function sandboxedChat() {
    return COPY.SANDBOXED;
  }

  function supportOpenedChat() {
    return COPY.SUPPORT.opened;
  }

  function paymentOpenedChat() {
    return `${COPY.PAYMENT.opened} ${COPY.PAYMENT.waiting}`;
  }

  function paymentWaitingChat() {
    return COPY.PAYMENT.waiting;
  }

  function paymentNotOpenedChat() {
    return `${fillOnce(COPY.PAYMENT.notOpened, '{url}', COPY.PAYMENT.url)} ${COPY.PAYMENT.waiting}`;
  }

  function useCaseNotNeededChat() {
    return UC.notNeeded;
  }

  function checkBackStopped() {
    return COPY.CHECK_BACK.stopped;
  }

  function accountLabel(account) {
    return `${account.accountId} (${account.profile})`;
  }

  function listText(items) {
    if (items.length <= 2) return items.join(' and ');
    return `${items.slice(0, -1).join(', ')}, and ${items[items.length - 1]}`;
  }

  function fillOnce(text, token, value) {
    if (!text.includes(token)) throw new Error(`Copy no longer contains ${token}; update chat.js to match the product copy`);
    return text.replace(token, () => value);
  }

  function byProfileName(a, b) {
    const [x, y] = [a.profile.toLowerCase(), b.profile.toLowerCase()];
    if (x !== y) return x < y ? -1 : 1;
    return a.profile < b.profile ? -1 : a.profile > b.profile ? 1 : 0;
  }

  function profileLine(p) {
    if (p.status === 'signed_out' && p.accountId) return fillOnce(fillOnce(LIST.signedOut, '{profile}', p.profile), '{account ID}', p.accountId);
    if (p.status === 'failed' || p.status === 'signed_out') return fillOnce(LIST.couldntSignIn, '{profile}', p.profile);
    if (p.accountId) return fillOnce(fillOnce(LIST.knownNotChecked, '{profile}', p.profile), '{account ID}', p.accountId);
    return fillOnce(LIST.notChecked, '{profile}', p.profile);
  }

  function profileChoices(profiles) {
    const sorted = [...profiles].sort(byProfileName);
    const labels = [...sorted.map(profileLine), LIST.newSignIn];
    return { profiles: sorted, labels, numbered: labels.length > LIST.maxButtons };
  }

  function profilesChat(profiles, signedIn) {
    const { profiles: sorted, labels, numbered } = profileChoices(profiles);
    const lines = labels.map((label, i) => (numbered ? `${i + 1}. ${label}` : `- ${label}`)).join('\n');
    const checking = sorted.some((p) => p.status === 'not_checked') ? `${LIST.checking} ` : '';
    return `${signedIn ? LIST.intro : LIST.noAccountIntro}\n\n${lines}\n\n${checking}${numbered ? LIST.numberedQuestion : LIST.question}`;
  }

  function checkedProfileChat(account) {
    return fillOnce(fillOnce(COPY.ROWS['1h'].message.slice(0, checkedButtons.index), '{profile}', account.profile), '{accountId}', account.accountId);
  }

  function profileCheckFailedChat(profile) {
    return fillOnce(COPY.ROWS['1i'].message, '{profile}', profile);
  }

  function unreachableChat() {
    return COPY.ROWS['1j'].message;
  }

  function unsupportedAccountChat() {
    return COPY.ROWS['1k'].message;
  }

  function accountsChat(accounts) {
    const text = fillOnce(COPY.ROWS['1a'].message.replace(ONE_ACCOUNT, ''), '{n}', String(accounts.length));
    return fillOnce(text, '{account ID and profile for each}', listText(accounts.map(accountLabel)));
  }

  function confirmOneChat(account) {
    return fillOnce(oneQuestion, '{account ID and profile}', accountLabel(account));
  }

  function cliChat(variant) {
    const template = COPY.ROWS['1b'].message.replace(BUTTONS, '');
    if ((template.match(CHOICES) || []).length !== 2) throw new Error('Row 1b no longer has its two {a | b} choices; update chat.js to match the product copy');
    return pick(template, variant === 'old' ? 1 : 0);
  }

  function levelQuestion() {
    return `${COPY.ACCESS_LEVEL.chat}\n\n${COPY.CYBER_MODELS.note}`;
  }

  const CYBER_NAMES = Object.freeze(['mythos', 'glm', 'daybreak']);
  function cyberReply(name) {
    return CYBER_NAMES.includes(name) ? COPY.CYBER_MODELS[name] : null;
  }

  function supportLinked(text) {
    return text.replace(SUPPORT_PHRASE, `${SUPPORT_PHRASE} (${SUPPORT.url})`);
  }

  function rowChat(row, state) {
    const raw = COPY.ROWS[row].chat === COPY.NONE ? null : COPY.ROWS[row].chat;
    const buttons = raw && raw.match(BUTTONS);
    const followUp = buttons ? raw.slice(0, buttons.index) : raw;
    const text = FLOW.textFor(row, state);
    const shown = SUPPORT.rows.includes(row) ? supportLinked(text) : text;
    return { row, text, followUp, options: buttons ? buttonLabels(buttons[1]) : null, chat: followUp ? `${shown}\n\n${followUp}` : shown };
  }

  function statusChat(row, state) {
    const out = rowChat(row, state);
    if (!state.request || COPY.ROWS[row].message.includes('{accountId}')) return out;
    const lead = fillOnce(fillOnce(COPY.STATUS_LEAD, '{accountId}', state.accountId), '{submitted}', FLOW.formatDate(state.request.submittedAt));
    return Object.assign({}, out, { lead, chat: `${lead}\n\n${out.chat}` });
  }

  const OFF_SCRIPT_TOPICS = Object.freeze(Object.keys(COPY.OFF_SCRIPT));
  function offScriptChat(topic) {
    return OFF_SCRIPT_TOPICS.includes(topic) ? COPY.OFF_SCRIPT[topic] : null;
  }

  function afterApprovalSteps(useCase, availability) {
    const submitted = !!(useCase && useCase.ok && useCase.found);
    const available = !!(availability && availability.ok && availability.agreement === 'AVAILABLE');
    const unknown = !(useCase && useCase.ok) && !(availability && availability.ok);
    return { useCase: !submitted && !available && !unknown, payment: !!(availability && availability.ok && availability.payment), unknown };
  }

  function claudeReady(availability) {
    return !!(availability && availability.ok && availability.agreement === 'AVAILABLE' && availability.authorization !== 'NOT_AUTHORIZED' && !availability.payment);
  }

  function firstCallQuestion() {
    return COPY.ROWS['10'].chat;
  }

  function afterApprovalPart(part) {
    if (part === 'useCase') return { chat: UC.offer, options: [UC.yes, UC.skip] };
    if (part === 'payment') return { chat: COPY.PAYMENT.text, options: [COPY.PAYMENT.yes, COPY.PAYMENT.no] };
    if (part === 'firstCall') return { chat: firstCallQuestion(), options: [OPTIONS.yes, OPTIONS.no] };
    throw new Error(`Unknown after-approval step "${part}"`);
  }

  function thenPart(text, part) {
    if (!part) return { chat: text, options: null };
    const p = afterApprovalPart(part);
    return { chat: text ? `${text}\n\n${p.chat}` : p.chat, options: p.options };
  }

  function approvedChat(row, state, part) {
    return thenPart(rowChat(row, state).text, part);
  }

  function nextUseCaseField(answers) {
    const a = answers || {};
    return USE_CASE_ORDER.find((f) => (f !== 'otherIndustry' || a.industry === OTHER) && (a[f] === undefined || a[f] === null)) || null;
  }

  function useCaseQuestion(field) {
    const spec = USE_CASE_FIELDS[field];
    if (!spec) throw new Error(`Unknown use case question "${field}"`);
    if (field === 'industry') {
      const choices = spec.choices.map((label, i) => ({ number: i + 1, label }));
      return { field, chat: `${UC.industry}\n\n${choices.map((c) => `${c.number}. ${c.label}`).join('\n')}`, options: null, choices, typed: false };
    }
    if (spec.choices) return { field, chat: UC[field], options: [...spec.choices], choices: spec.choices.map((label, i) => ({ number: i + 1, label })), typed: false };
    return { field, chat: UC[field], options: null, choices: null, typed: true, max: spec.max };
  }

  function checkUseCaseAnswer(field, text) {
    const spec = USE_CASE_FIELDS[field];
    if (!spec || spec.choices) throw new Error(`"${field}" isn't a typed answer`);
    const value = String(text === undefined || text === null ? '' : text).trim();
    const length = Array.from(value).length;
    if (length === 0) return { ok: false, reason: 'empty', max: spec.max };
    if (length < spec.min) return { ok: false, reason: 'short', max: spec.max };
    if (length > spec.max) return { ok: false, reason: 'long', max: spec.max };
    return { ok: true, value };
  }

  function useCaseTooLong(max) {
    return fillOnce(UC.tooLong, '{max}', String(max));
  }

  function industryText(answers) {
    return answers.industry === OTHER ? answers.otherIndustry : UC.industryChoices[answers.industry];
  }

  function useCaseAllChat() {
    return `${UC.allIntro}\n${UC.allLines.map((line, i) => `${i + 1}. ${line}`).join('\n')}`;
  }

  function useCaseFormSpec() {
    const F = UC.form;
    return {
      title: F.title,
      fields: [
        { name: 'company', label: F.company, max: USE_CASE_FIELDS.company.max },
        { name: 'website', label: F.website, max: USE_CASE_FIELDS.website.max },
        { name: 'users', label: F.users, choices: [...UC.userChoices] },
        { name: 'industry', label: F.industry, choices: [...UC.industryChoices] },
        { name: 'useCases', label: F.useCases, max: USE_CASE_FIELDS.useCases.max, multiline: true },
      ],
    };
  }

  const squash = (t) => String(t).toLowerCase().replace(/[^a-z0-9]/g, '');
  function matchChoice(choices, text) {
    const t = String(text).trim();
    if (/^\d+$/.test(t)) {
      const n = Number(t);
      return n >= 1 && n <= choices.length ? n - 1 : null;
    }
    const want = squash(t.replace(/^(your|our|my|the)\s+/i, ''));
    const i = choices.findIndex((c) => squash(c) === squash(t) || squash(c.replace(/^Your\s+/, '')) === want);
    return i >= 0 ? i : null;
  }

  function oneLine(line, blocks) {
    const at = [];
    let from = 0;
    for (let k = 1; k <= 5; k++) {
      const m = new RegExp(`(?:^|\\s)${k}\\s*[.)]\\s`).exec(line.slice(from));
      if (!m) break;
      at.push({ k, start: from + m.index, body: from + m.index + m[0].length });
      from = from + m.index + m[0].length;
    }
    if (at.length === 5 && /^\s*1\s*[.)]/.test(line)) {
      at.forEach((a, n) => { blocks[a.k] = line.slice(a.body, n + 1 < at.length ? at[n + 1].start : line.length); });
      return true;
    }
    const parts = line.split(',');
    if (parts.length < 5) return false;
    const who = matchChoice(UC.userChoices, parts[2]);
    const industry = /^\s*other\b/i.test(parts[3]) ? OTHER : matchChoice(UC.industryChoices, parts[3]);
    if (who === null || industry === null) return false;
    parts.slice(0, 4).forEach((p, n) => { blocks[n + 1] = p; });
    blocks[5] = parts.slice(4).join(',');
    return true;
  }

  function firstAnswers(filled) {
    if (filled.length < 2 || filled.length > 4) return false;
    if (!/^\S+\.\S+$/.test(filled[1].trim())) return false;
    if (filled.length >= 3 && matchChoice(UC.userChoices, filled[2]) === null) return false;
    if (filled.length >= 4 && !/^\s*other\b/i.test(filled[3]) && matchChoice(UC.industryChoices, filled[3]) === null) return false;
    return true;
  }

  function parseAllAnswers(text) {
    const lines = String(text === undefined || text === null ? '' : text).replace(/\r\n?/g, '\n').split('\n');
    const blocks = {};
    let at = 0;
    const starts = [];
    for (let k = 1; k <= 5; k++) {
      const i = lines.findIndex((l, j) => j >= at && new RegExp(`^\\s*${k}\\s*[.):]\\s?`).test(l));
      if (i >= 0) {
        starts.push({ k, i });
        at = i + 1;
      }
    }

    const before = starts.length ? lines.slice(0, starts[0].i).filter((l) => l.trim()).length : 0;
    if (starts.length >= 2 && before <= 1) {
      starts.forEach(({ k, i }, n) => {
        const end = n + 1 < starts.length ? starts[n + 1].i : lines.length;
        const first = lines[i].replace(new RegExp(`^\\s*${k}\\s*[.):]\\s?`), '');
        blocks[k] = [first, ...lines.slice(i + 1, end)].join('\n');
      });
    } else {
      const filled = lines.filter((l) => l.trim());
      if (filled.length >= 5) {
        filled.slice(0, 4).forEach((l, n) => { blocks[n + 1] = l; });
        blocks[5] = filled.slice(4).join('\n');
      } else if (firstAnswers(filled)) {

        filled.forEach((l, n) => { blocks[n + 1] = l; });
      } else if (filled.length === 1 && oneLine(filled[0], blocks)) {

      } else if (filled.length === 1 && !filled[0].includes(',')) {
        blocks[1] = filled[0];
      } else return { readable: false, answers: {}, unmatched: {}, problems: {} };
    }
    const answers = {};
    const unmatched = {};
    const problems = {};
    const typed = (field, value) => {
      if (value === undefined) return;
      const checked = checkUseCaseAnswer(field, value);
      if (checked.ok) answers[field] = checked.value;
      else if (checked.reason !== 'empty') problems[field] = checked.reason;
    };
    typed('company', blocks[1]);
    typed('website', blocks[2]);
    if (blocks[3] !== undefined && blocks[3].trim()) {
      const u = matchChoice(UC.userChoices, blocks[3]);
      if (u === null) unmatched.users = blocks[3].trim();
      else answers.users = u;
    }
    if (blocks[4] !== undefined && blocks[4].trim()) {
      const other = /^\s*other\b\s*[:\-–—,]?\s*([\s\S]*)$/i.exec(blocks[4]);
      if (other) {
        answers.industry = OTHER;
        typed('otherIndustry', other[1]);
      } else {
        const i = matchChoice(UC.industryChoices, blocks[4]);
        if (i === null) unmatched.industry = blocks[4].trim();
        else answers.industry = i;
      }
    }
    typed('useCases', blocks[5]);
    return { readable: true, answers, unmatched, problems };
  }

  function useCaseConfirmChat(accountId, answers) {
    const values = [answers.company, answers.website, UC.userChoices[answers.users], industryText(answers), answers.useCases];
    const lines = UC.lines.map((label, i) => `- ${label}: ${values[i]}`).join('\n');
    return `${fillOnce(UC.confirm, '{accountId}', accountId)}\n\n${lines}\n\n${UC.confirmEnd}`;
  }

  function useCaseForm(answers) {
    return {
      companyName: answers.company,
      companyWebsite: answers.website,
      intendedUsers: USER_VALUES[answers.users],
      industryOption: INDUSTRY_VALUES[answers.industry],
      otherIndustryOption: answers.industry === OTHER ? answers.otherIndustry : '',
      useCases: answers.useCases,
    };
  }

  function withoutAnswer(answers, field) {
    const out = Object.assign({}, answers);
    delete out[field];
    if (field === 'industry') delete out.otherIndustry;
    return out;
  }

  function useCaseOutcome(kind, accountId) {
    if (!['done', 'pending', 'personalDetails', 'notYet', 'failed', 'skipped'].includes(kind)) throw new Error(`Unknown use case outcome "${kind}"`);
    return kind === 'done' ? fillOnce(UC.done, '{accountId}', accountId) : UC[kind];
  }

  return Object.freeze({
    USE_CASE_FIELDS, USE_CASE_ORDER, CHANGE_FIELDS, MARKETPLACE_PERMISSIONS, USE_CASE_PERMISSIONS, MODEL_CALL_PERMISSIONS, PAYMENT_URL: COPY.PAYMENT.url, OTHER_INDUSTRY: OTHER,
    afterApprovalSteps, claudeReady, useCaseAllChat, useCaseFormSpec, parseAllAnswers, matchChoice, firstCallQuestion, afterApprovalPart, thenPart, approvedChat, nextUseCaseField, useCaseQuestion, checkUseCaseAnswer, useCaseTooLong,
    useCaseConfirmChat, useCaseForm, withoutAnswer, useCaseOutcome,
    useCaseChangeChat: () => UC.changeWhich,
    marketplaceChat: () => COPY.MARKETPLACE.text,
    permissionsFor, policyStatement, otherKinds, adminMessage, blockedAdminMessage,

    useCasePermissionChat: (refused) => (refused === 'limited' ? COPY.USE_CASE_PERMISSION.limited : refused ? COPY.USE_CASE_PERMISSION.blocked : COPY.USE_CASE_PERMISSION.text),
    modelCallChat: (refused) => (refused === 'limited' ? COPY.MODEL_CALL.limited : refused ? COPY.MODEL_CALL.blocked : COPY.MODEL_CALL.text),
    paymentChat: () => COPY.PAYMENT.text,
    OPTIONS, SUPPORT_ROWS: SUPPORT.rows, SUPPORT_URL: SUPPORT.url, accountLabel, introChat, namedChat, driftChat, signInChat, claudeCodeTip, accountsChat, confirmOneChat, cliChat, ssoChat, cantContinueChat, installerChat, nodeChat, nodeOpenedChat, nodeDeclinedChat,
    permissionChat, checkBackQuestion, checkBackDeclined, supportOpenedChat, paymentOpenedChat, paymentNotOpenedChat, paymentWaitingChat, useCaseNotNeededChat, updateRequiredChat, couldntCheckChat, sandboxedChat, checkBackStopped, levelQuestion, cyberReply, CYBER_NAMES, rowChat, statusChat, offScriptChat, OFF_SCRIPT_TOPICS,
    loginCommand, newProfileName, profileLine, profileChoices, profilesChat, checkedProfileChat, profileCheckFailedChat, unreachableChat, unsupportedAccountChat,
  });
});
