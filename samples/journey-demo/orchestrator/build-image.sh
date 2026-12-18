#!/usr/bin/env sh
# Construit l'image de démo greenapi/journey-demo:<version de greenapi> (P11-T02).
#   ./build-image.sh            (Podman si présent, sinon Docker)
#   GREENAPI_RUNTIME=docker ./build-image.sh
# Ensuite greenapi doctor --lab la reconnaît. Tant qu'elle n'est pas publiée
# (P03-T01), elle voyage dans le bundle hors ligne comme un fichier :
#   docker save -o journey-demo.tar greenapi/journey-demo:<version>
#   greenapi prefetch --export greenapi-bundle.tar --include journey-demo.tar
# puis, après import, docker load -i <cache greenapi>/files/journey-demo.tar
set -eu
here=$(cd "$(dirname "$0")" && pwd)
if [ -n "${GREENAPI_RUNTIME:-}" ]; then
  runtime=$GREENAPI_RUNTIME
elif command -v podman >/dev/null 2>&1; then
  runtime=podman
else
  runtime=docker
fi
version=${GREENAPI_VERSION:-$(python3 -c "import greenapi; print(greenapi.__version__)" 2>/dev/null || echo dev)}
image="greenapi/journey-demo:$version"
"$runtime" build --tag "$image" "$here"
echo "Built $image: $("$runtime" image inspect --format '{{.Id}}' "$image")"
