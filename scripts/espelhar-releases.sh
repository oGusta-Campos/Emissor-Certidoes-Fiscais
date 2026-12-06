#!/usr/bin/env bash
# Espelha as releases de SOURCE_REPOSITORY em TARGET_REPOSITORY.
# Requer: gh (autenticado por GH_TOKEN com contents:write no destino), jq, curl.
set -euo pipefail

SOURCE="${SOURCE_REPOSITORY:?defina SOURCE_REPOSITORY}"
TARGET="${TARGET_REPOSITORY:?defina TARGET_REPOSITORY}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

list_releases() {
  local repo="$1" page=1 chunk
  while :; do
    chunk="$(gh api "repos/$repo/releases?per_page=100&page=$page")"
    [ "$(jq 'length' <<<"$chunk")" -eq 0 ] && break
    jq -c '.[]' <<<"$chunk"
    page=$((page + 1))
  done
}

list_releases "$SOURCE" | jq -s 'map(select(.draft | not)) | sort_by(.published_at)' > "$WORK/source.json"
list_releases "$TARGET" | jq -s '.' > "$WORK/target.json"
latest_tag="$(gh api "repos/$SOURCE/releases/latest" --jq '.tag_name' 2>/dev/null || true)"
echo "Releases na origem: $(jq length "$WORK/source.json"); mais recente: ${latest_tag:-nenhuma}"

created=0
for index in $(seq 0 $(( $(jq length "$WORK/source.json") - 1 ))); do
  release="$(jq -c ".[$index]" "$WORK/source.json")"
  tag="$(jq -r '.tag_name' <<<"$release")"
  existing="$(jq -c --arg tag "$tag" 'map(select(.tag_name == $tag)) | first // empty' "$WORK/target.json")"

  if [ -n "$existing" ] && [ "$(jq -r '.draft' <<<"$existing")" = "false" ]; then
    # Já publicada: só completa arquivos que faltem (nunca substitui os existentes).
    missing="$(jq -r --argjson have "$(jq '[.assets[].name]' <<<"$existing")" \
      '.assets[] | select(.name as $n | $have | index($n) | not) | .name' <<<"$release")"
    [ -z "$missing" ] && continue
    id="$(jq -r '.id' <<<"$existing")"
    echo "$tag: completando arquivos faltantes"
  elif [ -n "$existing" ]; then
    id="$(jq -r '.id' <<<"$existing")"
    echo "$tag: retomando rascunho de execução anterior"
  else
    echo "$tag: criando release"
    id="$(jq '{tag_name, name, body: (.body // ""), prerelease, draft: true}' <<<"$release" \
      | gh api -X POST "repos/$TARGET/releases" --input - --jq '.id')"
    created=$((created + 1))
  fi

  have="$(gh api "repos/$TARGET/releases/$id/assets?per_page=100" --jq '[.[].name]')"
  jq -c '.assets[]' <<<"$release" | while read -r asset; do
    name="$(jq -r '.name' <<<"$asset")"
    if jq -e --arg n "$name" 'index($n)' <<<"$have" >/dev/null; then continue; fi
    size="$(jq -r '.size' <<<"$asset")"
    file="$WORK/asset"
    curl -fsSL --retry 4 -o "$file" "$(jq -r '.browser_download_url' <<<"$asset")"
    if [ "$(stat -c %s "$file")" != "$size" ]; then
      echo "::error::$tag/$name: tamanho baixado difere da origem" >&2; exit 1
    fi
    gh api -X POST "https://uploads.github.com/repos/$TARGET/releases/$id/assets?name=$(jq -rn --arg n "$name" '$n|@uri')" \
      -H "Content-Type: $(jq -r '.content_type // "application/octet-stream"' <<<"$asset")" \
      --input "$file" --jq '.name' >/dev/null
    echo "  enviado: $name"
    rm -f "$file"
  done

  # Publica (ou mantém publicada) sem mexer no "latest"; o latest é acertado no fim.
  gh api -X PATCH "repos/$TARGET/releases/$id" -F draft=false -f make_latest=false --jq '.html_url' >/dev/null
done

if [ -n "$latest_tag" ]; then
  latest_id="$(gh api "repos/$TARGET/releases/tags/$latest_tag" --jq '.id')"
  current="$(gh api "repos/$TARGET/releases/latest" --jq '.tag_name' 2>/dev/null || true)"
  if [ "$current" != "$latest_tag" ]; then
    gh api -X PATCH "repos/$TARGET/releases/$latest_id" -f make_latest=true --jq '.tag_name' >/dev/null
    echo "Marcada como latest: $latest_tag"
  fi
fi
echo "Concluído. Releases novas: $created"
