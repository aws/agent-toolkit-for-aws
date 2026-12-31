'use strict';
// Settings the test suite replaces, so it can run the skill against stand-ins instead of AWS. Only a test
// preload (node --require <preload> bedrock_access.js) calls setTestOverrides(); a normal run never does, so
// none of these can be changed from the environment, a project's files or the agent's command line.

const NAMES = Object.freeze([
  'accessHome', // the state folder
  'confirmReadMs', // how long a confirmation must be on screen before it can be answered
  'checkBack', // { everyMs, limitMs } for watch
  'signinTimeoutMs',
  'pickedCheckMs',
  'awsCli', // the aws program to run
  'installerLauncher', // a Node.js script run in place of an installer or a browser
  'startupAdvisorApi', // values merged over startup_advisor_api.js's DEFAULT_CONFIG
  'controlPlaneApi', // values merged over bedrock_api.js's DEFAULT_CONFIG
]);

let current = Object.freeze({});

/**
 * Replaces the test settings. Throws on a name that isn't one of NAMES.
 * @param {object} values
 */
function setTestOverrides(values) {
  const unknown = Object.keys(values || {}).filter((name) => !NAMES.includes(name));
  if (unknown.length) throw new Error(`Unknown test override: ${unknown.join(', ')}`);
  current = Object.freeze(Object.assign({}, values));
}

/**
 * @param {string} name one of NAMES
 * @returns {*} the test's value, or undefined in a normal run
 */
function testOverride(name) {
  return Object.prototype.hasOwnProperty.call(current, name) ? current[name] : undefined;
}

module.exports = { NAMES, setTestOverrides, testOverride };
