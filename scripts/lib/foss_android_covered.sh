#!/bin/bash
# shellcheck shell=bash
#
# Hide Google's SDK from one command, for foss_android_sdk.sh.
# Sourced, not executed. Expects from the caller: GOOGLE_SDK.

# Run a command with <cover> bind-mounted over Google's SDK, in a user+mount
# namespace. Root in the outer namespace may mount; the nested one maps back
# to our uid so the JVM finds $HOME (getpwuid) instead of /root.
covered() {
	local cover="$1"
	shift
	# Google's SDK deleted: nothing to cover, and no folder to mount on.
	[[ -d $GOOGLE_SDK ]] || {
		"$@"
		return
	}
	# shellcheck disable=SC2016 # $0, $1 and $@ belong to the inner sh
	unshare --user --map-root-user --mount \
		sh -c 'mount --bind "$0" "$1" && shift && exec "$@"' "$cover" "$GOOGLE_SDK" \
		unshare --user --map-user="$(id -u)" --map-group="$(id -g)" "$@"
}

# An EMPTY directory over Google's SDK: proves a configured build reads only
# $FOSS_SDK, since any leftover reference to Google's path finds nothing.
cmd_hidden() {
	local empty rc=0
	empty="$(mktemp -d)"
	covered "$empty" "$@" || rc=$?
	rmdir "$empty"
	return "$rc"
}
