#!/bin/bash
# Run one research-admin command inside the `papers` container -- Mac Mini only.
#
#   job.sh <task> <research-admin arguments...>
#   job.sh daily nightly        the 05:30 job: refresh if Zotero changed, then discover
#   job.sh weekly weekly        the Saturday 07:00 email
#
# <task> names the log (~/apps/papers/logs/<task>.log) and the lock. A non-zero exit
# pushes the tail of the log to ntfy (topic in ~/apps/papers/.jobs.env) and is passed on.
# Scheduled by the LaunchAgents in this folder; see deploy/README.md.
set -u
TASK="${1:?usage: job.sh <task> <research-admin arguments...>}"
shift
. "$(dirname "$0")/lib.sh"
run_job "$DOCKER" exec papers research-admin "$@"
