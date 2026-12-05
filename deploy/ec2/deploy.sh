#!/usr/bin/env bash
# Implantação do LexGraph numa EC2 com Docker Compose (testado para Ubuntu 24.04; serve também 22.04 e Debian).
#
# Na raiz do clone:
#   bash deploy/ec2/deploy.sh             instala o Docker se faltar, cria o .env, baixa o acervo, sobe e confere
#   bash deploy/ec2/deploy.sh atualizar   git pull e sobe de novo (estado, acervo e .env preservados)
#   bash deploy/ec2/deploy.sh status      contêineres e saúde
#   bash deploy/ec2/deploy.sh logs [api|caddy]
#   bash deploy/ec2/deploy.sh backup      copia o banco (SQLite) para backups/
#   bash deploy/ec2/deploy.sh reiniciar | parar
#
# Variáveis opcionais, lidas só quando o .env ainda não existe:
#   NEURALAKE_API_KEY=...  chave da IA. Sem ela o script pergunta (se houver terminal) ou sobe sem IA.
#   HTTPS=0                não usa o domínio <ip>.sslip.io; serve só HTTP no IP.
#   DOMINIO=...            domínio próprio já apontado para o IP (HTTPS automático).
#   IP_PUBLICO=...         IP público, quando a detecção automática não servir (ex.: Elastic IP recém-associado).
# Lidas sempre:
#   ACERVO=0               não baixa o acervo normativo.
#   ACERVO_URL=...         outro endereço do pacote do acervo (.tar.gz, .gz ou o .duckdb puro).
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  exec sudo -E bash "$0" "$@"
fi
export HOME="${HOME:-/root}"

cd "$(dirname "$0")/../.."
RAIZ=$(pwd)
ACERVO_URL="${ACERVO_URL:-https://github.com/LucasAlexSant/hacka-direito/releases/download/acervo/leis.duckdb.tar.gz}"
ACERVO_ARQUIVO=data/acervo/leis.duckdb
# Vira 1 quando o acervo chega nesta execução: a API é recriada para ligar o grafo às normas na partida.
ACERVO_NOVO=0
COMPOSE=(docker compose -f docker-compose.yml -f deploy/ec2/docker-compose.ec2.yml)

info() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
aviso() { printf '\033[1;33m[aviso] %s\033[0m\n' "$*" >&2; }
falha() { printf '\033[1;31m[erro] %s\033[0m\n' "$*" >&2; exit 1; }

valor_env() { grep -E "^$1=" .env 2>/dev/null | tail -n 1 | cut -d= -f2- || true; }

instalar_docker() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 \
      && docker buildx version >/dev/null 2>&1; then
    systemctl enable --now docker >/dev/null 2>&1 || true
    return
  fi
  # shellcheck disable=SC1091
  . /etc/os-release
  if [ "${ID:-}" = amzn ]; then
    falha "Amazon Linux não traz o Docker Compose nem o buildx. Use uma instância Ubuntu 24.04."
  fi
  info "Instalando o Docker"
  # Numa instância recém-criada, as atualizações automáticas seguram o apt por alguns minutos: espera em vez de falhar.
  echo 'DPkg::Lock::Timeout "900";' > /etc/apt/apt.conf.d/99lexgraph-lock
  curl -fsSL https://get.docker.com | sh
  systemctl enable --now docker
  docker compose version >/dev/null 2>&1 || falha "Docker instalado, mas sem o plugin compose."
}

garantir_memoria() {
  local mem_kb
  mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
  if [ "$mem_kb" -lt 6000000 ] && [ -z "$(swapon --show --noheadings 2>/dev/null)" ]; then
    info "Instância com $((mem_kb / 1024)) MB de RAM: criando 4 GB de swap para o build e o acervo"
    fallocate -l 4G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile >/dev/null
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi
}

ip_publico() {
  if [ -n "${IP_PUBLICO:-}" ]; then
    echo "$IP_PUBLICO"
    return
  fi
  local token ip=""
  token=$(curl -fsS -m 2 -X PUT http://169.254.169.254/latest/api/token \
    -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' 2>/dev/null || true)
  if [ -n "$token" ]; then
    ip=$(curl -fsS -m 2 -H "X-aws-ec2-metadata-token: $token" \
      http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || true)
  fi
  if [ -z "$ip" ]; then
    ip=$(curl -fsS -m 5 https://checkip.amazonaws.com 2>/dev/null | tr -d '[:space:]' || true)
  fi
  echo "$ip"
}

criar_env() {
  if [ -f .env ]; then
    info "Usando o .env existente (edite-o ou apague-o para gerar de novo)"
    return
  fi
  info "Criando o .env"
  local chave="${NEURALAKE_API_KEY:-}" dominio="${DOMINIO:-}" ip segredo provedores=""
  if [ -z "$chave" ] && [ -t 0 ]; then
    read -r -s -p "Cole a NEURALAKE_API_KEY (ou Enter para subir sem IA): " chave
    echo
  fi
  [ -n "$chave" ] && provedores=neuralake
  if [ -z "$dominio" ] && [ "${HTTPS:-1}" != 0 ]; then
    ip=$(ip_publico)
    if [[ "$ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then
      dominio="${ip//./-}.sslip.io"
    else
      aviso "IP público não encontrado; seguindo só com HTTP."
    fi
  fi
  segredo=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
  (
    umask 077
    cat > .env <<EOF
# Gerado por deploy/ec2/deploy.sh em $(date -u +%Y-%m-%dT%H:%MZ). Depois de editar: bash deploy/ec2/deploy.sh

# Endereço servido pelo Caddy. Vazio = só HTTP no IP. Com um domínio apontado para o IP (ex.: <ip-com-traços>.sslip.io),
# o certificado HTTPS sai sozinho.
DOMINIO=$dominio

# Data de referência do cenário da demonstração.
LEXGRAPH_DATE=2026-12-05

# Login por perfil simulado (1 = ligado). Qualquer pessoa com o endereço entra: use só dados fictícios.
LEXGRAPH_DEMO_LOGIN=1
# Segredo dos tokens de sessão: mantém os logins válidos depois de reinícios. Não compartilhe.
LEXGRAPH_AUTH_SECRET=$segredo

# Provedores que podem receber dados (separados por vírgula). neuralake = respostas de IA.
LEXGRAPH_APPROVED_PROVIDERS=$provedores
NEURALAKE_API_KEY=$chave

# Verificação das premissas pelo Jev (TypeSafe). Para ligar: LEXGRAPH_JEV=1, a chave abaixo e "typesafe" nos provedores.
LEXGRAPH_JEV=0
TYPESAFE_API_KEY=

# Monitor DataJud (exige "datajud" nos provedores) e webhook de notificações (exige "webhook").
DATAJUD_API_KEY=
LEXGRAPH_WEBHOOK_URL=
EOF
  )
  [ -n "$chave" ] || aviso "Sem NEURALAKE_API_KEY: a IA fica indisponível. Preencha no .env e rode o deploy de novo."
}

baixar_acervo() {
  local tmp="$1"
  curl -fL --retry 3 --retry-delay 5 -o "$tmp/pacote" "$ACERVO_URL" || return 1
  case "$ACERVO_URL" in
    *.tar.gz | *.tgz) tar -xzf "$tmp/pacote" -C "$tmp" || return 1 ;;
    *.gz) gunzip -c "$tmp/pacote" > "$tmp/leis.duckdb" || return 1 ;;
    *) mv "$tmp/pacote" "$tmp/leis.duckdb" || return 1 ;;
  esac
  [ -s "$tmp/leis.duckdb" ] || return 1
  chmod 0644 "$tmp/leis.duckdb" && mv "$tmp/leis.duckdb" "$ACERVO_ARQUIVO"
}

preparar_acervo() {
  mkdir -p data/acervo
  chmod 0755 data data/acervo
  if [ ! -s "$ACERVO_ARQUIVO" ] && [ -s data/leis.duckdb ]; then
    info "Movendo data/leis.duckdb para $ACERVO_ARQUIVO"
    mv data/leis.duckdb "$ACERVO_ARQUIVO"
    ACERVO_NOVO=1
  fi
  if [ -s "$ACERVO_ARQUIVO" ]; then
    chmod 0644 "$ACERVO_ARQUIVO"
    info "Acervo normativo presente ($(du -h "$ACERVO_ARQUIVO" | cut -f1))"
    return
  fi
  if [ "${ACERVO:-1}" = 0 ]; then
    aviso "ACERVO=0: subindo sem o acervo normativo."
    return
  fi
  info "Baixando o acervo normativo de $ACERVO_URL"
  local tmp
  tmp=$(mktemp -d "$RAIZ/data/.acervo.XXXXXX")
  if baixar_acervo "$tmp"; then
    echo "Acervo pronto ($(du -h "$ACERVO_ARQUIVO" | cut -f1))."
    ACERVO_NOVO=1
  else
    aviso "Não foi possível obter o acervo. A aplicação sobe sem ele; veja a seção \"Acervo\" em deploy/ec2/README.md."
  fi
  rm -rf "$tmp"
}

subir() {
  info "Construindo a imagem e subindo os contêineres (5 a 10 minutos na primeira vez)"
  local extra=()
  [ "$ACERVO_NOVO" = 1 ] && extra=(--force-recreate)
  if ! "${COMPOSE[@]}" up -d --build --remove-orphans "${extra[@]}"; then
    "${COMPOSE[@]}" logs --tail 80 api || true
    falha "Os contêineres não subiram. Veja os registros acima."
  fi
}

conferir_https() {
  local dominio
  dominio=$(valor_env DOMINIO)
  [ -n "$dominio" ] || return 0
  info "Aguardando o certificado HTTPS de $dominio"
  for _ in $(seq 1 36); do
    if curl -fsS -m 5 --resolve "$dominio:443:127.0.0.1" "https://$dominio/api/health" >/dev/null 2>&1; then
      echo "HTTPS ativo."
      return 0
    fi
    sleep 5
  done
  "${COMPOSE[@]}" logs --tail 30 caddy || true
  aviso "O certificado de $dominio não saiu em 3 minutos (portas 80/443 fechadas no security group?). Voltando para HTTP."
  sed -i 's/^DOMINIO=.*/DOMINIO=/' .env
  "${COMPOSE[@]}" up -d caddy
}

conferir_http() {
  for _ in $(seq 1 24); do
    if curl -fsS -m 5 http://127.0.0.1/api/health >/dev/null 2>&1; then
      return 0
    fi
    sleep 5
  done
  falha "A API não respondeu pelo Caddy na porta 80. Rode: bash deploy/ec2/deploy.sh logs"
}

resumo() {
  local dominio url ip
  dominio=$(valor_env DOMINIO)
  if [ -n "$dominio" ]; then
    url="https://$dominio"
  else
    ip=$(ip_publico)
    url="http://${ip:-IP-DA-INSTANCIA}"
  fi
  printf '\n\033[1;32mLexGraph no ar: %s\033[0m\n' "$url"
  echo "  Swagger:  $url/docs"
  if [ -s "$ACERVO_ARQUIVO" ]; then echo "  Acervo:   carregado"; else echo "  Acervo:   ausente"; fi
  if [ -n "$(valor_env NEURALAKE_API_KEY)" ]; then echo "  IA:       NeuraLake configurada"; else echo "  IA:       sem chave (preencha NEURALAKE_API_KEY no .env)"; fi
  echo
  echo "  Atualizar:  bash deploy/ec2/deploy.sh atualizar"
  echo "  Registros:  bash deploy/ec2/deploy.sh logs"
  echo "  Backup:     bash deploy/ec2/deploy.sh backup"
}

implantar() {
  instalar_docker
  garantir_memoria
  criar_env
  preparar_acervo
  subir
  if [ -n "$(valor_env DOMINIO)" ]; then conferir_https; fi
  [ -n "$(valor_env DOMINIO)" ] || conferir_http
  resumo
}

atualizar() {
  info "Buscando a versão nova do código"
  # O clone pode pertencer a outro usuário (ex.: ubuntu); o git recusa repositórios alheios rodando como root.
  sudo -u "$(stat -c %U .)" git pull --ff-only
  implantar
}

backup() {
  mkdir -p backups
  local nome
  nome="lexgraph-$(date +%Y%m%d-%H%M%S).sqlite"
  "${COMPOSE[@]}" exec -T api python -c "import sqlite3; s = sqlite3.connect('/app/state/lexgraph.sqlite'); d = sqlite3.connect('/app/state/backup.sqlite'); s.backup(d); d.close(); s.close()"
  "${COMPOSE[@]}" cp api:/app/state/backup.sqlite "backups/$nome"
  "${COMPOSE[@]}" exec -T api rm -f /app/state/backup.sqlite
  echo "Cópia salva em $RAIZ/backups/$nome"
}

case "${1:-implantar}" in
  implantar | subir) implantar ;;
  atualizar) atualizar ;;
  status) "${COMPOSE[@]}" ps ;;
  logs) "${COMPOSE[@]}" logs -f --tail 200 ${2:+"$2"} ;;
  backup) backup ;;
  reiniciar) "${COMPOSE[@]}" restart ;;
  parar) "${COMPOSE[@]}" down ;;
  *) falha "Comando desconhecido: $1. Use: implantar, atualizar, status, logs, backup, reiniciar ou parar." ;;
esac
