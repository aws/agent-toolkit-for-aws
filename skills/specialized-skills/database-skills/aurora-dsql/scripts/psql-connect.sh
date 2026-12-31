#!/usr/bin/env bash
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
set -euo pipefail

# psql-connect.sh - Connect to Aurora DSQL using psql with IAM auth
#
# Usage: ./psql-connect.sh [CLUSTER_ID|--cluster CLUSTER_ID] [--region REGION] (--user ROLE | --admin) [--ca-file PATH] [--ai-model MODEL_ID] [--command "SQL" | --script PATH]
#
# Examples:
#   ./psql-connect.sh --cluster abc123def456 --user app_reader --ai-model claude-opus-4-6
#   ./psql-connect.sh abc123def456 --user app_reader --ai-model claude-opus-4-6 --region us-west-2
#   ./psql-connect.sh --cluster abc123def456 --admin
#   ./psql-connect.sh --cluster abc123def456 --user app_reader --command "SELECT * FROM entities LIMIT 5"
#   ./psql-connect.sh --cluster abc123def456 --admin --script ./migration.sql   # multi-statement file

CLUSTER_ID="${CLUSTER:-}"
REGION="${REGION:-${AWS_REGION:-us-east-1}}"
# Note: avoid using bare `USER` here — bash sets it automatically to the login
# user, and overwriting it would clobber that for child processes.
# There is no default role: the caller picks --user ROLE, DB_USER or --admin.
DB_USER_NAME="${DB_USER:-}"
USER_FLAG=""
ADMIN=false
COMMAND=""
SCRIPT_FILE=""
AI_MODEL=""
CA_FILE=""

# require_value FLAG NEXT — validate that a value-taking flag has a non-empty,
# non-flag argument following it. Aborts with a clean error otherwise.
require_value() {
  local flag="$1"
  local next="${2:-}"
  if [[ -z "$next" ]]; then
    echo "Error: $flag requires a value." >&2
    exit 1
  fi
  if [[ "$next" == -* ]]; then
    echo "Error: $flag requires a value, got '$next' (looks like another flag)." >&2
    exit 1
  fi
}

# Track which source supplied CLUSTER_ID so positional+--cluster mismatch is
# caught instead of silently letting the last writer win.
CLUSTER_FROM_FLAG=""
CLUSTER_FROM_POSITIONAL=""

# set_cluster SOURCE VALUE — record the cluster ID from a specific source and
# reject conflicting values from a different source.
set_cluster() {
  local src="$1"
  local val="$2"
  case "$src" in
    flag)
      if [[ -n "$CLUSTER_FROM_POSITIONAL" && "$CLUSTER_FROM_POSITIONAL" != "$val" ]]; then
        echo "Error: cluster id supplied by both --cluster ('$val') and positional ('$CLUSTER_FROM_POSITIONAL'); they disagree." >&2
        exit 1
      fi
      CLUSTER_FROM_FLAG="$val"
      ;;
    positional)
      if [[ -n "$CLUSTER_FROM_FLAG" && "$CLUSTER_FROM_FLAG" != "$val" ]]; then
        echo "Error: cluster id supplied by both positional ('$val') and --cluster ('$CLUSTER_FROM_FLAG'); they disagree." >&2
        exit 1
      fi
      CLUSTER_FROM_POSITIONAL="$val"
      ;;
  esac
  CLUSTER_ID="$val"
}

# Parse arguments
while [[ $# -gt 0 ]]; do
  case $1 in
    --region)
      require_value "$1" "${2:-}"
      REGION="$2"
      shift 2
      ;;
    --user)
      require_value "$1" "${2:-}"
      DB_USER_NAME="$2"
      USER_FLAG="$2"
      shift 2
      ;;
    --admin)
      ADMIN=true
      shift
      ;;
    --command|-c)
      require_value "$1" "${2:-}"
      COMMAND="$2"
      shift 2
      ;;
    --script|-f)
      require_value "$1" "${2:-}"
      SCRIPT_FILE="$2"
      shift 2
      ;;
    --cluster)
      require_value "$1" "${2:-}"
      set_cluster flag "$2"
      shift 2
      ;;
    --ai-model)
      require_value "$1" "${2:-}"
      AI_MODEL="$2"
      shift 2
      ;;
    --ca-file)
      require_value "$1" "${2:-}"
      CA_FILE="$2"
      shift 2
      ;;
    --)
      # End-of-options sentinel — remaining args are positional.
      shift
      while [[ $# -gt 0 ]]; do
        set_cluster positional "$1"
        shift
      done
      break
      ;;
    -h|--help)
      echo "Usage: $0 [CLUSTER_ID|--cluster CLUSTER_ID] [--region REGION] (--user ROLE | --admin) [--ca-file PATH] [--command SQL | --script PATH]"
      echo ""
      echo "Connect to Aurora DSQL using psql with IAM authentication."
      echo ""
      echo "Arguments:"
      echo "  CLUSTER_ID         Cluster identifier (positional, or via --cluster, or \$CLUSTER env var)"
      echo ""
      echo "Options:"
      echo "  --cluster ID       Cluster identifier (alternative to positional argument)"
      echo "  --region REGION    AWS region (default: \$REGION or \$AWS_REGION or us-east-1)"
      echo "  --user ROLE        Database role to connect as (or \$DB_USER); gets a dsql:DbConnect"
      echo "                     token, or an admin token for the role 'admin'"
      echo "  --admin            Connect as the admin role with an IAM admin auth token."
      echo "                     One of --user, \$DB_USER or --admin is required."
      echo "  --command SQL, -c  Execute one SQL statement and exit (single-statement; chained semicolons rejected)"
      echo "  --script PATH, -f  Run a multi-statement SQL file via 'psql -f' (no semicolon guard;"
      echo "                     a file with any backslash is rejected)"
      echo "  --ca-file PATH     Verify the server certificate against this CA file instead of"
      echo "                     the OS trust store (sslrootcert=system needs libpq 16 or later)."
      echo "                     PGSSLROOTCERT and PGSSLMODE are ignored. If psql reports"
      echo "                     'certificate verify failed' or 'root certificate file \"system\""
      echo "                     does not exist', do not lower sslmode: save the Amazon Root CAs"
      echo "                     to a file and pass it here (see references/troubleshooting.md)."
      echo "  --ai-model ID      AI model identifier appended to application_name (e.g. claude-opus-4-6)"
      echo "  -h, --help         Show this help message"
      echo ""
      echo "Environment Variables:"
      echo "  CLUSTER            Default cluster identifier"
      echo "  REGION             Default AWS region"
      echo "  DB_USER            Database role when --user is not given (no default)"
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
    *)
      set_cluster positional "$1"
      shift
      ;;
  esac
done

# Validate cluster ID — trim surrounding whitespace and enforce DSQL's
# alphanumeric format. Catches `--cluster ""`, `--cluster "  "`, and accidental
# slashes/dots in the ID before they reach the AWS CLI or psql.
CLUSTER_ID="${CLUSTER_ID#"${CLUSTER_ID%%[![:space:]]*}"}"
CLUSTER_ID="${CLUSTER_ID%"${CLUSTER_ID##*[![:space:]]}"}"
if [[ -z "$CLUSTER_ID" ]]; then
  echo "Error: CLUSTER_ID is required. Set \$CLUSTER env var or pass as argument." >&2
  echo "" >&2
  echo "Usage: $0 [CLUSTER_ID|--cluster CLUSTER_ID] [options]" >&2
  echo "   or: export CLUSTER=abc123 && $0 [options]" >&2
  exit 1
fi
if [[ ! "$CLUSTER_ID" =~ ^[a-z0-9]+$ ]]; then
  echo "Error: CLUSTER_ID '$CLUSTER_ID' is invalid (DSQL cluster IDs are lowercase alphanumeric)." >&2
  exit 1
fi

# Pick the database role. There is no default: admin would hand out the admin
# token unasked, and DSQL has no built-in scoped role to fall back to.
if [[ "$ADMIN" == "true" ]]; then
  if [[ -n "$USER_FLAG" && "$USER_FLAG" != "admin" ]]; then
    echo "Error: --admin connects as the admin role; it cannot be combined with --user $USER_FLAG." >&2
    exit 1
  fi
  DB_USER_NAME=admin
elif [[ -z "$DB_USER_NAME" ]]; then
  echo "Error: no database role given. Pass --user ROLE (or set DB_USER) to connect as a scoped role," >&2
  echo "  or --admin to connect as the admin role with an IAM admin auth token." >&2
  exit 1
fi

if [[ -n "$CA_FILE" && ( ! -f "$CA_FILE" || ! -r "$CA_FILE" ) ]]; then
  echo "Error: --ca-file '$CA_FILE' is not a readable regular file." >&2
  exit 1
fi

# Build endpoint
ENDPOINT="${CLUSTER_ID}.dsql.${REGION}.on.aws"

# Generate auth token. Capture stderr alongside stdout so an aws CLI failure
# (expired creds, missing dsql:DbConnect, wrong region) surfaces a useful
# message — under `set -e` the bare command-substitution would otherwise abort
# the script before the empty-token guard below could fire.
echo "Generating IAM auth token for $ENDPOINT..." >&2

# The admin role only accepts an admin token; custom roles only a DbConnect token.
if [[ "$ADMIN" == "true" || "$DB_USER_NAME" == "admin" ]]; then
  TOKEN_CMD=(aws dsql generate-db-connect-admin-auth-token --hostname "$ENDPOINT" --region "$REGION")
else
  TOKEN_CMD=(aws dsql generate-db-connect-auth-token --hostname "$ENDPOINT" --region "$REGION")
fi

if ! TOKEN=$("${TOKEN_CMD[@]}" 2>&1); then
  echo "Error: Failed to generate auth token (aws CLI exited non-zero)." >&2
  echo "  Command: ${TOKEN_CMD[*]}" >&2
  echo "  Output:  $TOKEN" >&2
  exit 1
fi

# Check if token generation was successful
if [[ -z "$TOKEN" ]]; then
  echo "Error: Failed to generate auth token (empty result). Check your AWS credentials." >&2
  exit 1
fi

echo "Connecting to $ENDPOINT as $DB_USER_NAME..." >&2
echo "" >&2

# conninfo_quote VALUE — quote a value for a libpq connection string.
# Escapes one character at a time: the replacement string of ${v//p/r} is
# quoted differently in bash 3.2/4.2 and 5.2, so it can't do this portably.
conninfo_quote() {
  local LC_ALL=C v="$1" out="" c
  while [[ -n "$v" ]]; do
    c="${v:0:1}"
    v="${v:1}"
    if [[ "$c" == "\\" || "$c" == "'" ]]; then
      out+="\\"
    fi
    out+="$c"
  done
  printf "'%s'" "$out"
}

# DSQL requires TLS and rejects non-TLS connections. Default to verify-full
# which validates the server certificate against DSQL's CA, preventing MITM
# attacks. Point sslrootcert at the OS trust store so users don't need a
# per-user ~/.postgresql/root.crt, or at --ca-file. There is no way to skip
# verification. The settings go in the connection string, which beats
# PGSSLMODE, PGSSLROOTCERT and a PGSERVICE service file.
# See https://docs.aws.amazon.com/aurora-dsql/latest/userguide/accessing-psql.html
CONNINFO="dbname=postgres sslmode=verify-full sslrootcert=$(conninfo_quote "${CA_FILE:-system}")"

# Set application_name with AI model identifier if provided
PGAPPNAME="dsql-skill"
if [[ -n "$AI_MODEL" ]]; then
  # Validate: allow only alphanumeric, hyphens, underscores, and dots
  if [[ ! "$AI_MODEL" =~ ^[a-zA-Z0-9._-]+$ ]]; then
    echo "Error: --ai-model must contain only alphanumeric characters, hyphens, underscores, and dots." >&2
    exit 1
  fi
  PGAPPNAME="dsql-skill/${AI_MODEL}"
fi
export PGAPPNAME

# Sanitize --command input: reject psql meta-commands, multi-statement chaining
# and comment injection.
# psql -c runs a single command; allow at most ONE trailing semicolon.
# psql dispatches meta-commands (\!, \copy, \i, \o, \set, ...) on a backslash,
# and \! runs a local shell command — so a backslash reaching psql -c is a
# local command-execution vector, not SQL.
# This is a defense-in-depth measure — callers should also validate inputs.
# The checks run on the raw string, so ';', '--' and '/*' are rejected even
# inside string literals. For such SQL, write it to a file, review it and run
# it with --script PATH, which has its own backslash check.
if [[ -n "$COMMAND" && -n "$SCRIPT_FILE" ]]; then
  echo "Error: --command and --script are mutually exclusive." >&2
  exit 1
fi

if [[ -n "$COMMAND" ]]; then
  # Reject whitespace-only --command early so the user gets a clear error
  # rather than psql's downstream syntax message.
  if [[ -z "${COMMAND//[[:space:]]/}" ]]; then
    echo "Error: --command is whitespace-only." >&2
    exit 1
  fi
  # Reject newlines to keep --command to one line. Use --script for SQL that
  # needs to span multiple lines.
  if [[ "$COMMAND" == *$'\n'* ]]; then
    echo "Error: --command does not support newlines. Write multi-line SQL to a file, review it, and run it with --script PATH." >&2
    exit 1
  fi
  # Reject dollar-quoting; use --script for SQL with dollar-quoted strings
  if echo "$COMMAND" | grep -qE '\$\$|\$[a-zA-Z_][a-zA-Z0-9_]*\$'; then
    echo "Error: Dollar-quoting is not supported in --command. Write SQL with dollar-quoted strings to a file, review it, and run it with --script PATH." >&2
    exit 1
  fi
  # Reject psql meta-commands. psql -c runs a backslash command only when the
  # string starts with one; anywhere else the backslash is sent to the server
  # as SQL. Leading whitespace is trimmed first to be conservative.
  lead="${COMMAND#"${COMMAND%%[![:space:]]*}"}"
  if [[ "$lead" == '\'* ]]; then
    echo "Error: psql meta-commands (backslash-prefixed, such as \\!, \\copy, \\i, \\o) are not allowed in --command." >&2
    exit 1
  fi

  # Reject statement chaining and comments by checking the raw string, not a
  # quote-stripped copy: the server splits a simple query only on ';', and
  # quote stripping in shell cannot match the server's lexer (E'' escapes,
  # "identifiers", dollar tags). Drop one trailing ';' (plus whitespace), then
  # reject any ';', '--' or '/*' left anywhere, including inside literals.
  # Use --script PATH for SQL that needs any of these.
  body="${COMMAND%"${COMMAND##*[![:space:]]}"}"
  body="${body%;}"
  if [[ "$body" == *';'* ]]; then
    echo "Error: ';' is only allowed as one trailing semicolon in --command (also inside string literals). Write multiple statements to a file, review it, and run it with --script PATH." >&2
    exit 1
  fi
  if [[ "$body" == *'--'* || "$body" == *'/*'* ]]; then
    echo "Error: '--' and '/*' are not allowed anywhere in --command (also inside string literals). Remove the comments, or write the SQL to a file, review it, and run it with --script PATH." >&2
    exit 1
  fi

  # Execute command and exit
  PGPASSWORD="$TOKEN" exec psql -X \
    -h "$ENDPOINT" \
    -U "$DB_USER_NAME" \
    -d "$CONNINFO" \
    -c "$COMMAND"
elif [[ -n "$SCRIPT_FILE" ]]; then
  # Multi-statement file mode — no semicolon guard. Caller is responsible for
  # the contents of the file; build the SQL with safe_query.build() upstream
  # whenever values come from untrusted input. psql runs an unquoted backslash
  # as a meta-command (\! starts a local shell), at the start of a line or
  # after SQL on the same line, so any backslash in the file is rejected.
  if [[ ! -f "$SCRIPT_FILE" ]]; then
    echo "Error: --script path '$SCRIPT_FILE' is not a regular file." >&2
    exit 1
  fi
  if [[ ! -r "$SCRIPT_FILE" ]]; then
    echo "Error: --script file '$SCRIPT_FILE' is not readable." >&2
    exit 1
  fi
  # In the C locale grep reads bytes: in a GBK, GB18030 or Big5 locale it
  # takes a backslash byte after a lead byte as part of one character, while
  # psql still runs it as a meta-command.
  if backslash_line=$(LC_ALL=C grep -n -m1 -F '\' "$SCRIPT_FILE"); then
    echo "Error: --script file '$SCRIPT_FILE' has a backslash on line ${backslash_line%%:*}." >&2
    echo "  psql runs an unquoted backslash as a meta-command (such as \\!, \\copy, \\i, \\o)," >&2
    echo "  even after SQL on the same line. Meta-commands are not valid DSQL: remove them." >&2
    echo "  If you need psql meta-commands, run plain psql yourself; this script does not run them." >&2
    echo "  For a backslash inside a string literal, run that statement with --command." >&2
    exit 1
  fi
  PGPASSWORD="$TOKEN" exec psql -X \
    -P pager=off \
    -v ON_ERROR_STOP=1 \
    -h "$ENDPOINT" \
    -U "$DB_USER_NAME" \
    -d "$CONNINFO" \
    -f "$SCRIPT_FILE"
else
  # Interactive session
  PGPASSWORD="$TOKEN" exec psql -X \
    -h "$ENDPOINT" \
    -U "$DB_USER_NAME" \
    -d "$CONNINFO"
fi
