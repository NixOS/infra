mkdir -p "$LOGS_DIRECTORY/~workers/"
# This is for public logs at nixpkgs-update-logs.nixos.org/~workers
exec > >(rotatelogs -eD "$LOGS_DIRECTORY/~workers/%Y-%m-%d-${WORKER_NAME}.stdout.log" 86400)
exec 2> >(rotatelogs -eD "$LOGS_DIRECTORY/~workers/%Y-%m-%d-${WORKER_NAME}.stderr.log" 86400 >&2)

socket=/run/nixpkgs-update-supervisor/work.sock

function run-nixpkgs-update {
	exit_code=0
	set -x
	timeout 6h "${NIXPKGS_UPDATE_BIN}" update-batch --pr --outpaths --nixpkgs-review \
		--nixpkgs-review-opt 'extra-nixpkgs-config={ allowBroken = false; }' \
		--nixpkgs-review-opt num-eval-workers=3 \
		--nixpkgs-review-opt max-memory-size=4096 \
		"$attr_path $payload" || exit_code=$?
	set +x
	if [ $exit_code -eq 124 ]; then
		echo "Update was interrupted because it was taking too long."
	fi
	if [[ -n $request_id ]]; then
		previous_id=$request_id
		read -r request_id </proc/sys/kernel/random/uuid
		msg="DONE2 $previous_id $exit_code $request_id"
	else
		msg="DONE $attr_path $exit_code"
	fi
}

msg=
request_id=
while true; do
	if [[ ! -S $socket ]]; then
		sleep 5
		continue
	fi
	# Keep the request ID across lost replies. After a rollback never turn
	# a tagged completion into a bare DONE for a potentially different job.
	if [[ $socket -ef $socket.v2 ]]; then
		if [[ -z $request_id ]]; then
			read -r request_id </proc/sys/kernel/random/uuid
			msg="READY2 $request_id"
		fi
	elif [[ -n $request_id || -z $msg ]]; then
		request_id=
		msg=READY
	fi
	response=$(echo "$msg" | socat -t5 UNIX-CONNECT:"$socket" - || true)
	case "$response" in
	"") # connection error; retry
		sleep 5
		;;
	NOJOBS)
		msg=
		request_id=
		sleep 60
		;;
	JOB\ *)
		read -r attr_path payload <<<"${response#JOB }"
		# If one worker is initializing the nixpkgs clone, the other will
		# try to use the incomplete clone, consuming a bunch of jobs and
		# throwing them away. So we use a crude locking mechanism to
		# run only one worker when there isn't a nixpkgs directory yet.
		# Once the directory exists and this initial lock is released,
		# multiple workers can run concurrently.
		lockdir="$XDG_CACHE_HOME/.nixpkgs.lock"
		if [ ! -e "$XDG_CACHE_HOME/nixpkgs" ] && mkdir "$lockdir"; then
			trap 'rmdir "$lockdir"' EXIT
			run-nixpkgs-update
			rmdir "$lockdir"
			trap - EXIT
			continue
		fi
		while [ -e "$lockdir" ]; do
			sleep 10
		done
		run-nixpkgs-update
		;;
	esac
done
