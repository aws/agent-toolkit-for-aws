'use strict';

(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.BedrockCopy = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const NONE = '—';
  const row = (outcome, message, alertTitle, chat) => Object.freeze({ outcome, message, alertTitle, chat });

  const ROWS = Object.freeze({
    '1': row(`Not signed in (chat only)`,
      `To request Bedrock model access, you'll need to sign in to the AWS account you want access for. Signing in confirms the account is yours, and the request applies only to that account. To sign in, run aws login in a terminal window (Terminal on macOS, or PowerShell on Windows). It opens AWS's sign-in page in your browser. On a machine with no browser, such as one you reach over SSH, add --remote to the command. Use the same sign-in you use for the AWS Management Console. If AWS says that sign-in isn't allowed to do this, it needs the SignInLocalDevelopmentAccess permissions from whoever manages your AWS access. When you're done, tell me, and I'll pick up where we left off. (In Claude Code, add: "You can also run it right here: type ! {command} and press Enter.") (If the session expired: "Your AWS sign-in has expired. To sign in again, run aws login in a terminal window (Terminal on macOS, or PowerShell on Windows). When you're done, tell me, and I'll pick up where we left off.") (For an account that isn't listed, when this machine already has a default profile: the command is aws login --profile {profile}, and after "Use the same sign-in you use for the AWS Management Console." add: "This saves the sign-in as a new profile, {profile}, so your other AWS sign-ins don't change." {profile} is bedrock-access, or bedrock-access-2 and so on if that name is taken.)`,
      NONE, NONE),
    '1a': row(`Choose an account (chat only)`,
      `I found {n} AWS accounts you're signed in to on this machine: {account ID and profile for each}. Which one do you want to request Bedrock model access for? (The list ends with "Use a different AWS account". One account: "I found one AWS account you're signed in to on this machine: {account ID and profile}. Do you want to request Bedrock model access for this account?" [Yes, use this AWS account] [Use a different AWS account])`,
      NONE, NONE),
    '1b': row(`AWS CLI needed (chat only)`,
      `To sign in, I need the AWS CLI, and {it isn't installed on this machine | your version is too old to support aws login}. Do you want me to {install | update} it with AWS's official installer? I'll ask before running anything. [Yes, {install | update} it] [No]`,
      NONE, NONE),
    '1c': row(`Sign in with IAM Identity Center (chat only)`,
      `Your AWS setup uses IAM Identity Center, so sign in by running aws sso login --profile {profile} in a terminal window (Terminal on macOS, or PowerShell on Windows). It opens your browser to your organization's sign-in page. When you're done, tell me, and I'll pick up where we left off. (Used in place of row 1's aws login step when the setup uses IAM Identity Center, and after the founder declines an AWS CLI update. {command} in the Claude Code line is the sign-in command shown: aws login, or aws sso login --profile {profile}.)`,
      NONE, NONE),
    '1d': row(`Can't continue (chat only)`,
      `I can't request Bedrock model access without an AWS sign-in, and signing in needs a current AWS CLI. When you're ready to install or update it, ask me again.`,
      NONE, NONE),
    '1e': row(`AWS CLI installer opened (chat only)`,
      `I've opened AWS's installer for the AWS CLI. Follow its steps, and enter your computer password or approve the Windows prompt when it asks. Tell me when it's done, and I'll continue. (If the installer can't open, or on Linux: "Installing the AWS CLI needs your password, so run this command in your own terminal, then tell me when it's done: {command}")`,
      NONE, NONE),
    '1f': row(`Node.js needed (chat only)`,
      `To request Bedrock model access from here, I need Node.js 18 or later, and {it isn't installed on this machine | your version is too old}. Do you want me to open the official Node.js installer? I'll ask before running anything. [Yes, open the installer] [No] (After yes: "I've opened the Node.js download page. Install the LTS version for your system, then tell me when it's done, and I'll continue." If they decline: "I can't request Bedrock model access without Node.js. When it's installed, ask me again.")`,
      NONE, NONE),
    '1g': row(`Choose another profile (chat only)`,
      `I found these other AWS profiles on this machine: {one line per profile, alphabetical: "{profile}: account {account ID}, signed out", "{profile}: account {account ID}, not checked yet", "{profile}: account not checked yet" or "{profile}: couldn't sign in"}, then "Sign in to an account that isn't listed". Checking a profile that isn't checked yet might ask you to sign in or approve something. Which one do you want to use? Reply with its number. (When no account is signed in, it starts: "You're not signed in to AWS on this machine right now, but I found these AWS profiles on your machine:". With 4 choices or fewer, they're buttons and the list isn't numbered, so it ends with "Which one do you want to use?". The sentence about checking appears only when a profile isn't checked yet.)`,
      NONE, NONE),
    '1h': row(`Profile checked (chat only)`,
      `{profile} is AWS account {accountId}. Do you want to request Bedrock model access for this AWS account? [Yes, use this AWS account] [Use a different AWS account]`,
      NONE, NONE),
    '1i': row(`Couldn't check a profile (chat only)`,
      `I couldn't get an AWS account for {profile}. If it asked you to sign in or approve something, finish that, then tell me, and I'll check again. Or choose another profile.`,
      NONE, NONE),
    '1j': row(`Couldn't reach AWS (chat only)`,
      `I couldn't reach AWS to check your sign-in. If you're on a VPN or a company network, check that it allows access to AWS, then tell me, and I'll try again.`,
      NONE, NONE),
    '1k': row(`Account outside the AWS commercial Regions (chat only)`,
      `Requesting Bedrock model access here isn't available for AWS GovCloud (US) or AWS China Regions accounts.`,
      NONE, NONE),
    '2': row(`Ready to submit`,
      `For account {accountId}, you can request access to {chosen models}. If you submit, AWS runs automated account checks, which usually take about 15 minutes, and may ask you to verify your identity with a government-issued photo ID and a selfie, using a link AWS emails to your account's root user email address. Submitting shares this AWS account ID with AWS to process your request. The request covers only the account you're signed in to. To request access for a different account, sign in to that account instead. [Submit request] [Cancel]`,
      NONE, `Do you want me to submit it?`),

    '3': row(`Not available right now`,
      `Requesting Bedrock model access in AWS Startup Advisor isn't available right now. Try again later.`,
      `Bedrock model access isn't available right now`, NONE),
    '4': row(`Couldn't submit`,
      `Something went wrong on our side, and your request wasn't submitted. Try again in a few minutes. [Try again] [Cancel]`,
      NONE, `Do you want me to try again?`),
    '5': row(`Already in progress`,
      `You already have a Bedrock model access request in progress for account {accountId}, submitted {submitted}. Current status: {status}.`,
      NONE, `Ask me anytime for an update.`),
    '5a': row(`No request yet (chat only)`,
      `You don't have a Bedrock model access request in progress for account {accountId}.`,
      NONE, `Do you want to request access?`),
    '6': row(`Request received (accepted by Startup Advisor)`,
      `We've received your request for account {accountId}, submitted {submitted}. AWS is running automated account checks, which usually take about 15 minutes. If AWS needs to verify your identity, it will email a verification link to your account's root user email address, usually within 20 minutes.`,
      `Bedrock model access request received`, `Ask me anytime for an update.`),
    '7': row(`In review (first ~30 minutes)`,
      `Your request is being reviewed. Automated checks usually take about 15 minutes. If AWS needs to verify your identity, it will email a verification link to your account's root user email address, usually within 20 minutes.`,
      NONE, `Ask me anytime for an update.`),
    '8': row(`Still in review (not resolved after ~30 minutes)`,
      `Your request is still in review. AWS may have emailed your account's root user a link to verify your identity, titled "Action Required: Verify Your Identity to Access Advanced Bedrock Models." The link is valid for 10 days, and once you start, you have 1 hour to finish. If you can't access that inbox, contact the person who set up your AWS account.`,
      `Check your email to continue your Bedrock model access request`, `Ask me anytime to check again.`),
    '9': row(`Reminder (not resolved on day 7)`,
      `Your Bedrock model access request is still in review. If AWS emailed your account's root user a verification link, finish it soon: the link expires 10 days after it was sent, and then you'll need to start a new request.`,
      `Reminder: finish your Bedrock model access request`, NONE),
    '10': row(`Approved`,
      `Your request is approved. Account {accountId} now has access to {chosen models}. (Standard only: To use frontier models later, start a new request and choose all models, including frontier models.)`,
      `Bedrock model access approved`, `Do you want help making your first call to a Bedrock model from this project?`),
    '11': row(`Already has access`,
      `Account {accountId} already has access to {chosen models}, so no changes were needed.`,
      `You already have Bedrock model access`, `Do you want help making your first call to a Bedrock model from this project?`),
    '12': row(`Not approved`,
      `We weren't able to approve your request for Amazon Bedrock model access at this time. If you have questions, please contact AWS Support.`,
      `Bedrock model access request not approved`, `Do you want me to open AWS Support in your browser? [Yes, open it] [No]`),
    '13': row(`Identity verification not completed (expired, failed or cancelled)`,
      `Identity verification wasn't completed, so the request closed. You can start a new request anytime. [Start new request]`,
      `Bedrock model access request closed`, `Do you want me to start a new request?`),
    '14': row(`Not available for this location`,
      `Requesting Bedrock model access in AWS Startup Advisor isn't available in your country or region. If you have questions or need assistance, please contact AWS Support.`,
      `Bedrock model access isn't available in your region`, `Do you want me to open AWS Support in your browser? [Yes, open it] [No]`),
    '15': row(`Couldn't finish`,
      `We couldn't finish reviewing your request because of a problem on our side. You can start a new request anytime. [Start new request]`,
      `Bedrock model access request couldn't be completed`, `Do you want me to start a new request?`),
    '16': row(`Not used at launch`,
      `Not used at launch.`,
      NONE, NONE),
  });

  return Object.freeze({
    NONE,
    ROWS,
    AWARENESS: Object.freeze({
      'Extension sign-in screen': `Connect your AWS account to get personalized alerts and recommendations, and to request Bedrock model access right from your IDE.`,
      'Extension README and Marketplace listing': `Startup-specific guidance and workflows for requesting Bedrock model access right from your IDE. Automated checks usually take about 15 minutes. Some requests also need a quick identity verification with a photo ID and a selfie. Once your startup is approved, you get access to models on Bedrock fast. Track your request without leaving your IDE.`,
      'Plugin README and skill description': `Startup-specific guidance and workflows for requesting Amazon Bedrock model access from your coding agent or IDE. Automated checks usually take about 15 minutes. Some requests need a quick identity verification. Approved startups get model access fast. Requires AWS sign-in.`,
    }),

    ENTRY_CARD: Object.freeze({
      title: 'Request Bedrock Model Access',
      text: 'Request Bedrock model access right from your IDE. Automated checks usually take about 15 minutes.',

      signedOutAction: 'Sign in to request access',

      standardText: 'Your account has access to standard Bedrock models. To use frontier models, start a new request and choose all models, including frontier models.',
      action: 'Request in chat',
      alertAction: 'Request Bedrock model access',
    }),

    CHAT_INTRO: 'AWS Startup Advisor: Request Bedrock model access from your coding agent.',
    PROMPTS_ITEM: 'Request Bedrock Model Access',

    PROMPTS_PAGE: Object.freeze({
      description: 'A benefit for startups using AWS Startup Advisor: have your coding agent request Bedrock model access for your AWS account. Automated checks usually take about 15 minutes.',
      whatItDoes: Object.freeze([
        "Confirms the AWS account you're signed in to, the same one AWS Startup Advisor uses, and never switches accounts without asking.",
        'Asks which models you need: standard models, or all models, including frontier models.',
        'Shows what will be shared with AWS (your AWS account ID and the access level) and submits only after you say yes.',
        "AWS runs automated account checks, which usually take about 15 minutes. If AWS needs to verify your identity, it emails your account's root user a link. The link is valid for 10 days, and verifying takes a few minutes with a photo ID and a selfie.",
        "Shows your request's status on the For you tab, with an alert when it changes. You can also ask your coding agent for an update anytime.",
        "After approval, helps you make a first call to a Bedrock model and, if you plan to use an older Claude model such as Claude Sonnet 4.6, submits Anthropic's one-time use case details with you.",
      ]),

      modelsTitle: 'Which models you can request',
      beforeYouStart: "Sign in to the AWS account you want access for. Your coding agent needs Node.js 18 or later to send the request. Accounts on the free account plan need to upgrade to a paid account plan first. Approval isn't guaranteed: AWS's automated checks decide.",
      howToUse: Object.freeze([
        Object.freeze({ title: 'Click Copy prompt', subtitle: 'The prompt is copied and your IDE chat opens.' }),
        Object.freeze({ title: 'Paste and send', subtitle: "Paste the prompt into your coding agent's chat and press Enter." }),
        Object.freeze({ title: 'Confirm your account and choose your models', subtitle: 'The agent asks before submitting anything.' }),
        Object.freeze({ title: 'Watch the For you tab', subtitle: "Your request's status and alerts appear there." }),
      ]),
    }),

    HANDOFF: Object.freeze({
      prompt: "Request Amazon Bedrock model access for my AWS account {accountId} with the AWS Startup Advisor skill bedrock-model-access-for-startups. If you don't have that skill, ask me whether to install the AWS Startup Advisor skills with this command: {install command}. If I say yes, run exactly that command, then read ~/.agents/skills/bedrock-model-access-for-startups/SKILL.md and follow it. If I say no, or the command fails, tell me I can install them from the AWS Startup Advisor extension, and don't do anything else.",
      copied: 'Prompt copied. Paste it into your coding agent.',
    }),

    CHECK_STATUS: Object.freeze({
      prompt: "What's the status of my Bedrock model access request for AWS account {accountId}? Use the AWS Startup Advisor skill bedrock-model-access-for-startups. If you don't have that skill, ask me whether to install the AWS Startup Advisor skills with this command: {install command}. If I say yes, run exactly that command, then read ~/.agents/skills/bedrock-model-access-for-startups/SKILL.md and follow it. If I say no, or the command fails, tell me I can install them from the AWS Startup Advisor extension, and don't do anything else.",
    }),

    NO_AGENT: 'To request access, open a coding agent such as Kiro, Cursor, GitHub Copilot or Claude Code and ask it to request Bedrock model access.',

    DIDNT_GET_EMAIL: Object.freeze({
      rows: Object.freeze(['8', '9']),
      text: 'AWS sends it to your AWS account\'s root user email address, with the subject "Action Required: Verify Your Identity to Access Advanced Bedrock Models." Check spam and email filters. The link is valid for 10 days, and once you start, you have 1 hour to finish. If you don\'t manage that inbox, ask the person who set up your AWS account.',
    }),

    TRACKER: Object.freeze({
      submitted: 'Submitted',
      checks: 'Automated checks',
      checksDetail: 'Usually about 15 minutes',

      checksFailed: 'Not completed',

      verify: 'Verify your identity',
      verifyFailed: 'Not completed',
      decision: 'Decision',

      outcomes: Object.freeze({ '3': 'Not available right now', '10': 'Approved', '11': 'Already has access', '12': 'Not approved', '13': 'Request closed', '14': 'Not available in your region', '15': "Couldn't finish" }),

      stale: "Couldn't refresh the status just now. Choose Check status in chat for the latest.",
    }),

    CARD_ACTIONS: Object.freeze({
      requestInChat: 'Request in chat',
      didntGetEmail: "Didn't get the email?",
      checkStatus: 'Check status in chat',
      tryIt: 'Try it in chat',
      requestAgain: 'Request again in chat',
      copyFix: 'Copy fix prompt',
    }),

    NAMED_ACCOUNT: Object.freeze({
      question: "Do you want to request Bedrock model access for account {accountId}, the one you're signed in to in AWS Startup Advisor?",
      yes: 'Yes, use this AWS account',
      other: 'Use a different AWS account',
      drift: "AWS Startup Advisor in your IDE is signed in to a different account, so its alerts won't show this request.",
    }),
    PERMISSION: Object.freeze({
      title: "Can't request Bedrock model access",

      text: 'AWS Startup Advisor needs these permissions to request Bedrock model access: {permissions}.',

      fixPrompt: `I'm using the AWS Startup Advisor extension and can't request Amazon Bedrock model access for my AWS account {accountId} because my AWS identity is missing the {permissions} permissions. Help me get them added, with the AWS Startup Advisor skill bedrock-model-access-for-startups. If you don't have that skill, first run aws sts get-caller-identity to see what I'm signed in as. Then give me the right fix for how IAM is managed here: a message for my admin, a change to my infrastructure as code, or the permission set in IAM Identity Center. Only run read-only commands, and never change IAM yourself.`,
      chatOffer: 'Do you want help adding these permissions?',
    }),
    AFTER_APPROVAL: Object.freeze({
      tryIt: "If my AWS account still needs Anthropic's one-time use case details for older Claude models, help me submit them with the bedrock-model-access-for-startups skill. Then write and run a minimal script that calls an Amazon Bedrock model with the Converse API, using my current AWS credentials, to confirm my model access works.",
      checklist: Object.freeze([
        "Claude models earlier than Claude Opus 4.7, such as Claude Sonnet 4.6, need Anthropic's one-time use case details before your account can use them. Your coding agent can submit them for you: choose Try it in chat. Or submit them in the Amazon Bedrock console: choose that model in the Model catalog and open it in the playground.",
      ]),
    }),

    CLAUDE_USE_CASE: Object.freeze({
      offer: "One more step, only if you plan to use an older Claude model, such as Claude Sonnet 4.6: before an AWS account's first call to one, Anthropic, the company that makes Claude, asks for a one-time description of how you'll use it. Claude Opus 4.7 and later, and other models, don't need this. It takes about a minute. Do you want to do it now?",
      yes: 'Yes, describe my use case',
      skip: 'Skip for now',
      company: "What's your company's name?",
      website: "What's your company's website? If you don't have one, a GitHub profile or project page works.",
      users: "Who will use what you're building?",
      userChoices: Object.freeze(['Your team', 'Your customers', 'Both']),
      industry: 'What industry are you in?',
      industryChoices: Object.freeze(['Agriculture', 'Customer Service', 'Education', 'Energy', 'Financial Services', 'Gaming', 'Government', 'Healthcare', 'Human Resources', 'Legal', 'Manufacturing', 'Marketing/Advertising', 'Media and Entertainment', 'Political campaigns', 'Retail', 'Sales', 'Software as a Service', 'Other']),
      otherIndustry: 'Which industry? Tell me in a few words.',
      useCases: 'In a sentence or two, what will you use Claude for? Leave out personal details, such as phone numbers or addresses.',

      allIntro: 'To describe your use case, reply with these five answers, one per line:',
      allLines: Object.freeze([
        "Your company's name",
        "Your company's website (if you don't have one, a GitHub profile or project page works)",
        "Who will use what you're building: your team, your customers, or both",
        'Your industry: Agriculture, Customer Service, Education, Energy, Financial Services, Gaming, Government, Healthcare, Human Resources, Legal, Manufacturing, Marketing/Advertising, Media and Entertainment, Political campaigns, Retail, Sales, Software as a Service, or Other (add a few words, like "Other: logistics")',
        "In a sentence or two, what you'll use Claude for (leave out personal details, such as phone numbers or addresses)",
      ]),
      form: Object.freeze({
        title: 'Claude use case details',
        company: 'Company name',
        website: 'Company website (a GitHub profile or project page works)',
        users: "Who will use what you're building?",
        industry: 'Industry',
        useCases: 'What will you use Claude for? (a sentence or two; leave out personal details)',
      }),
      tooLong: "That's longer than the form allows ({max} characters). Can you shorten it?",
      confirm: "Here's what I'll send to Anthropic through AWS for account {accountId}:",
      lines: Object.freeze(['Company', 'Website', 'Who will use it', 'Industry', 'Use case']),
      confirmEnd: 'Aggregated metrics from your usage of Anthropic models on Amazon Bedrock may be shared with Anthropic for security purposes. The details of your content will not be shared. Do you want me to submit it?',
      submit: 'Submit',
      change: 'Change something',
      changeWhich: 'Which answer do you want to change?',
      done: 'Done. Account {accountId} can use Claude models now.',
      pending: "Your details are in. Claude models usually start working for your account within a few minutes.",
      personalDetails: "AWS couldn't accept it because it looks like it includes personal details, such as a phone number or an address. Do you want to change your answers?",

      notYet: "AWS is still finishing setting up your account, so I couldn't send it yet. This usually takes a few minutes. Do you want me to try again?",
      retry: 'Try again',
      failed: "I couldn't submit it. You can submit it in the Amazon Bedrock console instead: choose a Claude model in the Model catalog.",
      skipped: "No problem. If you use Claude later, ask me and I'll do it then, or you can submit it in the Amazon Bedrock console.",
      notNeeded: "Your account is already set up for Claude, so there's nothing to do.",
    }),

    MARKETPLACE: Object.freeze({
      text: "Before your first call to some models, including Claude and GPT, AWS subscribes your account to the model through AWS Marketplace. Someone whose sign-in can subscribe (aws-marketplace:Subscribe, aws-marketplace:Unsubscribe and aws-marketplace:ViewSubscriptions) has to make that first call once. After that, anyone in your account can use the model. Your sign-in can't subscribe. Do you want help adding the permissions?",
      yes: 'Yes',
      no: 'No',
    }),

    USE_CASE_PERMISSION: Object.freeze({
      text: "Your sign-in can't check or submit Anthropic's one-time use case details. It needs the bedrock:GetUseCaseForModelAccess, bedrock:GetFoundationModelAvailability and bedrock:PutUseCaseForModelAccess permissions. Someone whose sign-in has them can also submit the details once in the Amazon Bedrock console. After that, anyone in your account can use the older Claude models. Do you want help adding the permissions?",

      blocked: "A policy in your AWS account or organization blocks your sign-in from checking or submitting Anthropic's one-time use case details. It's an explicit deny, so adding a permission won't change it: whoever manages that policy has to change it. Do you want help working out which policy it is and what to ask for?",

      limited: "A policy in your AWS account or organization doesn't allow your sign-in to check or submit Anthropic's one-time use case details. That policy sets the most your sign-in can do, so adding a permission won't change it: whoever manages that policy has to allow this in it. Do you want help working out which policy it is and what to ask for?",
    }),

    MODEL_CALL: Object.freeze({
      text: "Your sign-in isn't allowed to call Amazon Bedrock models. It needs the bedrock:InvokeModel and bedrock:InvokeModelWithResponseStream permissions. This is separate from your account's model access: each sign-in in the account also needs its own permissions. Do you want help adding them?",
      blocked: "A policy in your AWS account or organization blocks this call to Amazon Bedrock. It's an explicit deny, so adding a permission won't change it: whoever manages that policy has to change it. Do you want help working out which policy it is and what to ask for?",
      limited: "A policy in your AWS account or organization doesn't allow this call to Amazon Bedrock. That policy sets the most your sign-in can do, so adding a permission won't change it: whoever manages that policy has to allow the call in it. Do you want help working out which policy it is and what to ask for?",
    }),

    ADMIN_MESSAGE: Object.freeze({
      one: 'Hi, could you update {target} in AWS account {accountId}? My sign-in needs {permissions} {purpose}. This IAM policy statement covers it:',
      all: 'Hi, could you update {target} in AWS account {accountId}? My sign-in needs these permissions to use Amazon Bedrock models:',
      allStatements: 'These IAM policy statements cover them:',
      root: "Hi, I'm signed in as the root user of AWS account {accountId}, and AWS still refuses {permissions}. An AWS Organizations policy may be the cause. Could you check, and allow this for the account? I need this {purpose}.",
      blocked: 'Hi, a call I made to Amazon Bedrock from AWS account {accountId} was refused with an explicit deny in [policy]. The call was [action] on [resource], and my sign-in is {arn}. Could you change that policy so the call is allowed? If the policy limits which Regions we can use, which Region should I call instead?',
      limited: 'Hi, a call I made to Amazon Bedrock from AWS account {accountId} was refused because no [policy] allows it. The call was [action] on [resource], and my sign-in is {arn}. Could you change that so the call is allowed?',
      targets: Object.freeze({
        identity_center: 'the {name} permission set in IAM Identity Center',
        role: 'the IAM role {name}',
        iam_user: 'the IAM user {name}',
        unknown: 'my sign-in ({arn})',
      }),
      purposes: Object.freeze({
        request: 'to request Amazon Bedrock model access in AWS Startup Advisor',
        marketplace: 'so my first call to a model such as Claude on Amazon Bedrock can subscribe the account in AWS Marketplace',
        'use-case': "to submit Anthropic's one-time use case details for Claude on Amazon Bedrock",
        'model-call': 'to call Amazon Bedrock models',
      }),
      reasons: Object.freeze({
        'model-call': 'to call models',
        marketplace: "so the account's first call to a model such as Claude can subscribe it in AWS Marketplace",
        'use-case': "only for Claude models earlier than Claude Opus 4.7, to check and submit Anthropic's one-time use case details",
      }),
    }),

    PAYMENT: Object.freeze({
      text: "Your AWS account needs a verified payment method before it can use models sold through AWS Marketplace, such as Claude and GPT. Add one in the AWS Billing console under Payment preferences, then tell me, and I'll check again. Do you want me to open Payment preferences in your browser?",
      yes: 'Yes, open it',
      no: 'No',
      url: 'https://console.aws.amazon.com/billing/home#/paymentpreferences',
      opened: "I've opened Payment preferences in your browser.",
      waiting: "Tell me when you've added a payment method, and I'll check again.",
      notOpened: "Here's the link to Payment preferences: {url}",
    }),

    ACCESS_LEVEL: Object.freeze({
      chat: 'Which Bedrock models do you need? Standard models include Llama, Cohere, Kimi K, Claude Sonnet 4.6 and many more. All models adds frontier models, such as Claude Opus 5.5, Sonnet 5, Haiku 5.5 and Fable 5 and later, GPT 5.6 and later, and Grok 4.3 and later.',
      standard: 'Standard models only',
      all: 'All models, including frontier models',
    }),

    CYBER_MODELS: Object.freeze({
      note: "Note: this request doesn't grant Claude Mythos, GLM 5.3 from Z.ai, or OpenAI's Daybreak Red and Daybreak Blue models. Each is approved separately: Claude Mythos and the Daybreak models through the programs listed on their model cards in the Amazon Bedrock documentation, and GLM 5.3 through AWS Support.",
      mythos: "Claude Mythos isn't part of this request. Access is limited to organizations approved through Anthropic's Cyber Verification Program and Life Sciences Verification Program. The model card has the details: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-mythos-5-2.html",
      glm: "GLM 5.3 from Z.ai isn't part of this request. It needs a manual review, so ask AWS Support for GLM 5.3 model access: https://console.aws.amazon.com/support/home#/case/create?issueType=customer-service",
      daybreak: "OpenAI's Daybreak Red and Daybreak Blue models aren't part of this request. They're limited to eligible customers: access needs enrollment in Trusted Access for Cyber from OpenAI, then an access request on AWS. The model cards have the current requirements: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-cyber.html and https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-daybreak-blue-56-sol.html",
    }),
    CHOSEN_MODELS: Object.freeze({
      all: 'Amazon Bedrock models, including frontier models',
      standard: 'standard Amazon Bedrock models',
    }),
    CHIP: Object.freeze({ none: 'Not requested', inReview: 'In review', approved: 'Approved', notApproved: 'Not approved', closed: 'Closed' }),

    SUPPORT: Object.freeze({
      rows: Object.freeze(['12', '14']),
      text: 'AWS Support',
      url: 'https://console.aws.amazon.com/support/home#/case/create?issueType=customer-service',
      question: 'Do you want me to open AWS Support in your browser?',
      yes: 'Yes, open it',
      no: 'No',
      opened: "I've opened AWS Support in your browser.",
    }),

    STATUS_LEAD: 'Request for account {accountId}, submitted {submitted}:',

    OFF_SCRIPT: Object.freeze({
      credentials: "I can't accept access keys or passwords, and I haven't used or saved what you sent. I only check the AWS sign-in that's already on this machine. If those were real, deactivate them in the IAM console, because they're now in this chat.",
      reason: "I don't know the reason for the decision, and I won't guess at one. If you have questions about it, AWS Support is the place to ask.",
      account: "I can't choose the AWS account for you. Tell me which one to use.",

      'usage-data': "AWS Startup Advisor records only that you used this skill, and only if you accepted the AWS Startup Advisor plugin's usage-data notice. It never records account IDs, profile names, credentials or your use case answers. You can see or change your choice in the plugin's usage-data setting.",
      other: "I can't answer that from here. Everything I know about your request is in the messages I've shown you.",
    }),

    UPDATE_REQUIRED: 'This version of the AWS Startup Advisor skills is out of date. Update them, then ask me again.',

    COULDNT_CHECK: Object.freeze({
      status: "I couldn't check your request's status just now. This doesn't affect your request. Ask me again in a few minutes.",
      start: "I couldn't reach AWS Startup Advisor just now, so I can't start your request yet. Nothing was submitted. Ask me again in a few minutes.",
    }),

    SANDBOXED: "I can't continue from inside your coding agent's sandbox. On Windows it runs my commands as a separate account that can't use your AWS sign-in. Let the AWS Startup Advisor commands run outside the sandbox, then ask me again.",

    CHECK_BACK: Object.freeze({
      question: 'Do you want me to check every 3 minutes for the next 30 minutes?',
      yes: 'Yes, check for me',
      no: 'No thanks',
      declined: 'Ask me anytime for an update.',
      stopped: "I've stopped checking. Ask me anytime for an update.",
    }),
  });
});
