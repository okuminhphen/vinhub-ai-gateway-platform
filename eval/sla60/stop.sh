cd /tmp/vhsla15 || exit 1
touch stop
docker ps -q --filter label=com.docker.compose.project=vhzero-sla | xargs -r docker kill >/dev/null
